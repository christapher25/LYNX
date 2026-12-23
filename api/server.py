"""APP-3 server timeouts (R23-2b): the one place that starts the API with uvicorn. `python -m api.server`.
 - timeout_keep_alive: an idle connection is closed after a few seconds (slow-connection exhaustion);
 - h11_max_incomplete_event_size: a request line plus headers over 16 KiB is refused;
 - limit_concurrency: more than this many requests in flight get a 503 instead of queueing without bound;
 - timeout_graceful_shutdown: a stuck request cannot hold a restart.
The request-level timeouts (body 408, handler 504) are in api/guards.py, inside the application."""
from __future__ import annotations

OPTIONS = {"timeout_keep_alive": 5, "h11_max_incomplete_event_size": 16 * 1024, "limit_concurrency": 200, "timeout_graceful_shutdown": 10, "backlog": 128, "proxy_headers": False}


def main() -> None:
    import uvicorn
    uvicorn.run("api.main:app", host="127.0.0.1", port=8000, **OPTIONS)


if __name__ == "__main__":
    main()
