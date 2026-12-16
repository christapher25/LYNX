"""APP-3 request guards (R23-2b), pure ASGI so they run before anything else reads the request.
 - 413: a body over max_body bytes (the Content-Length header is checked first; a chunked body is read, bounded, and replayed to the app).
 - 408: the body did not arrive within body_timeout seconds (slow-body attack).
 - 504: the application did not answer within request_timeout seconds (nothing was sent yet).
The API is GET only, so a body is never needed; the limit is small."""
from __future__ import annotations

import asyncio
import json

MAX_BODY = 64 * 1024
BODY_TIMEOUT_S = 10.0
REQUEST_TIMEOUT_S = 30.0


async def _reply(send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), (b"cache-control", b"no-store"),
                            (b"connection", b"close")]})
    await send({"type": "http.response.body", "body": body})


class Guards:
    def __init__(self, app, max_body: int = MAX_BODY, body_timeout: float = BODY_TIMEOUT_S, request_timeout: float = REQUEST_TIMEOUT_S):
        self.app, self.max_body, self.body_timeout, self.request_timeout = app, max_body, body_timeout, request_timeout

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.lower(): v for k, v in scope["headers"]}
        replay = None
        if b"content-length" in headers or b"transfer-encoding" in headers:
            if b"content-length" in headers:
                try:
                    declared = int(headers[b"content-length"])
                except ValueError:
                    return await _reply(send, 400, "bad content-length")
                if declared < 0:
                    return await _reply(send, 400, "bad content-length")
                if declared > self.max_body:
                    return await _reply(send, 413, "request body too large")
            replay, early = await self._read_body(receive)
            if early is not None:
                return await _reply(send, *early)
        pending = list(replay or [])

        async def app_receive():
            return pending.pop(0) if pending else await receive()

        started = False

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await asyncio.wait_for(self.app(scope, app_receive, tracking_send), self.request_timeout)
        except asyncio.TimeoutError:
            if not started:
                await _reply(send, 504, "request timed out")

    async def _read_body(self, receive):
        messages, total = [], 0
        while True:
            try:
                msg = await asyncio.wait_for(receive(), self.body_timeout)
            except asyncio.TimeoutError:
                return None, (408, "request body timed out")
            if msg["type"] != "http.request":                              # the client went away
                return messages + [msg], None
            total += len(msg.get("body", b""))
            if total > self.max_body:
                return None, (413, "request body too large")
            messages.append(msg)
            if not msg.get("more_body", False):
                return messages, None
