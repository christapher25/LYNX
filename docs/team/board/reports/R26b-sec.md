# R26b security review (LEAD)

Head SHA: 52e0f07 (row26b/ca-scan-deadline; tests first in f5d6dd6)
Result: **CLEAR**

- Part 1: CA_TERMS gains "sub division" and "subdivision". No regex is involved (substring match after `_norm`), so no timing risk.
- `_http_get`:
  - streamed, with timeouts (10, 20), a monotonic 60 s deadline checked per 8 KB chunk, and a 5 MB cap;
  - the response is always closed;
  - status, shape and size errors raise ValueError; the deadline raises RequestDeadlineError, a requests.Timeout.
  - The bootstrap uses the same helper, and its failures are swallowed as before.
- Retries: tenacity, 3 attempts, backoff 2 s / 5 s plus up to 1 s jitter; the rate limiter sits inside each attempt; reraise. The worst case is 189 s per request (hard bound 249 s, because a read blocked at the deadline can last one more read timeout). Accepted: bounded, and the watchdog would show it.
- The watchdog is a daemon thread that only logs. It reads the shared state under the existing lock and is stopped and joined in `finally`. No kill path.
- Progress every 100 symbols under the lock; refresh mode has its own log sink, removed in `finally`.
- The `.json()` fallback for a response without iter_content exists only for test doubles; a real requests.Response always streams. Accepted.
- Log content: exception text names the symbol, year and HTTP status; no credential is involved (the NSE API is public).
- INFO: a permanent 4xx (e.g. 404) is retried 3 times, about 8 s wasted per such symbol-year. Harmless.

## Correction (LEAD): TESTER found that the deadline does not hold on a real socket
- My CLEAR accepted the "checked between chunks" design and the 249 s bound without testing against the real requests stack.
- With a real loopback server: a Content-Length trickle at 1 byte per 0.25 s was not cut (each byte resets the 20 s read timeout, and iter_content(8192) blocks in one urllib3 read), and trickled headers returned only after 31 s. Only chunked encoding was cut, which is the only case the fake models.
- Lesson added to my checklist: a timeout or deadline claim on network I/O is verified against a real loopback server, never only a fake.
- Round 2 asked: a timer from another thread that shuts down the recorded socket (header and body phases), a fresh connection per attempt, and loopback tests with the real stack.

## Security round 2, head 44cdadb (based on tester/R26b 06d544d): CLEAR
- **Checked on a real HTTPS loopback server**, as my new rule requires (scratchpad r26b_tls_probe.py: 127.0.0.1, self-signed cert, real requests stack, deadline scaled to 2 s). NSE is https, and DEV-A's loopback tests are plain http.
  - fast response: 0.02 s, ok;
  - trickled headers (1 byte per 0.25 s): **cut at 2.03 s**;
  - Content-Length body trickle: **cut at 2.00 s**;
  - silent TLS handshake: cut at 10.03 s (the connect timeout bounds it), surfaced as RequestDeadlineError;
  - no `ca-` timer thread left alive.
- Design reviewed:
  - the socket is recorded at `_new_conn`, `connect` (the TLS socket) and `getresponse` (a reused connection);
  - the timer kills it with shutdown, then detach and close (needed on Windows); a socket that appears after expiry is killed at once;
  - cancel and join in finally; the session is closed after a kill. Each refresh symbol uses its own session (line 621), so the close cannot hit another thread's request.
- Residual, accepted: a TLS handshake that trickles bytes (not silent) is bounded only by per-recv timeouts. That needs a hostile peer in the middle of the handshake; it is not the observed failure, and the watchdog would name it.
- The true worst case per symbol-year is 189 s plus limiter queueing (DEV-A).
