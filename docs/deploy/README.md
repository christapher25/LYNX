# Deployment plan (draft, 2026-12-22)

**No server, domain or Google Play account has been bought.** Training and the models stay on the laptop, so the server only serves.

Nothing here is deployed, started or signed up for. Files ending `.draft` do nothing until renamed and filled in. No real host name or secret
is written here; `example.invalid` and `CHANGE-ME` are placeholders.

## Layout on one small CPU server (2 or 4 GB)
| Part | How it runs | Listens on |
|---|---|---|
| Caddy (HTTPS) | host package | 80, 443: the only public ports besides SSH |
| API (`python -m api.server`) | systemd | 127.0.0.1:8000 (fixed in api/server.py:14) |
| Web (`next start`) | systemd | 127.0.0.1:3000 |
| Postgres 16, Redis 7 | docker compose | 127.0.0.1:5432, 127.0.0.1:6379 (config.py connects Redis to 127.0.0.1 only) |

API and web run on the host, not in containers, so no code change is needed (the API binds only the loopback address, which another
container could not reach). Neo4j is not used by the API and is not installed.

Firewall: allow 22 (your address only, keys only), 80, 443; deny the rest.

## Secrets (never in an image or the repository)
| What | Where on the server | Owner / mode |
|---|---|---|
| settings and passwords (`env.draft`) | /etc/lynx/api.env | root:lynx 0640 |
| master key | /etc/lynx/master.key (`LYNX_MASTER_KEY_FILE`) | lynx 0400 |
| wrapped data keys | /var/lib/lynx/keys.json (`LYNX_KEY_STORE_FILE`) | lynx 0600 |
| access-token hashes | /var/lib/lynx/token_hashes.json (`API_TOKEN_HASHES_PATH`) | lynx 0600 |
| trusted public keys | /etc/lynx/trusted_keys.json (`SNAPSHOT_TRUSTED_KEYS_PATH`) | root 0644 |

The key store is created with `python -m api.privacy` (see its `--help`); tables with `python -m api.privacy.userstore create-tables`.

## The signed snapshot
Made on the laptop with scripts/export_snapshot.py. **The private signing key never leaves the laptop** (no `SNAPSHOT_SIGNING_KEY_FILE` on the
server). Copy the file over SSH to a temporary name beside `data/processed/signal_snapshot/latest.json`, then rename it over (atomic). The API
checks the signature on every request (api/main.py, `load_snap`); a bad file gives 503, so keep the previous one as `latest.json.previous`.

**A new public key:** over SSH, add it to trusted_keys.json as a second entry in `{"keys": [...]}` *before* publishing a file signed with it.
The key file is re-read on each request, so no restart. Remove the old entry once no served file uses it. A key that may be stolen is removed
at once, and a newly signed file published. The public key travels over your own SSH session, never inside the snapshot.

## The trusted-proxy setting the rate limiter needs
The limiter counts by `request.client.host` (api/main.py:205). uvicorn already reads `X-Forwarded-For` from the addresses in
`FORWARDED_ALLOW_IPS` (its default is `127.0.0.1,::1`; read in the installed uvicorn's config.py). Set `FORWARDED_ALLOW_IPS=127.0.0.1`
explicitly. Caddy ignores the visitor's own `X-Forwarded-*` values by default and sets its own
([reverse_proxy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy), read 2026-12-22), so direct API users are counted per
address. Never set it to `*`. Note: api/ratelimit.py:4 says no proxy header is trusted; with uvicorn's default that is not so for loopback.

**The website** calls the API itself from 127.0.0.1. Before SEC-FIX-1 is merged, all web users share one 120-per-minute allowance: do not
invite users on that code. **After SEC-FIX-1:** the API reads the forwarded address from loopback only, by its own rule, with uvicorn's proxy
handling off, so `FORWARDED_ALLOW_IPS` is not needed; set `LYNX_WEB_BEHIND_PROXY=1` for the website so it passes on the address Caddy gives it.

## HTTPS
Caddy gets and renews certificates by itself when the names point at the server and ports 80 and 443 are open
([automatic HTTPS](https://caddyserver.com/docs/automatic-https), read 2026-12-22). `Host` is passed through, which the website's origin check
needs. Keep `LYNX_ENV=production` and `NODE_ENV=production` (secure cookie).

## Backups and restore test
`backup.sh.draft`: nightly database dump plus key store, token hashes and trusted keys, encrypted, copied off the server.
- **The master key is never in the same backup.** Keep one offline copy; without it the account data cannot be read.
- **Keep backups at most 30 days.** A deleted account's wrapped key is still in older backups, so a longer life breaks the 30-day deletion.
- Restore test, monthly and before launch: restore the newest dump into a scratch database, compare row counts per table, check the key
  store opens with the master key, delete the scratch database. Write down date and result. A backup never restored does not count.
- Provider disk snapshots are a second layer only (they include the master key: same 30-day limit, restrict access).

## Monitoring
- An outside check of `https://api.example.invalid/health` every few minutes; alert when not 200 or `"snapshot"` is not `present`.
- On the server: disk, memory, service restarts, certificate expiry, backup age, and the weekly snapshot's decision date.
- Logs go to the journal; set `MaxRetentionSec=90day` in journald (the project keeps logs 90 days). The purge command
  (`python -m api.privacy.userstore purge --log-dir ...`) needs a daily timer and `ACCOUNTING_RETENTION_YEARS` set.

## Rollback
Each release is a new folder `/opt/lynx/releases/<commit>` with its own venv and web build; `/opt/lynx/current` points to one. Deploy: build,
point `current` at it, restart both services, check `/health` and sign in. Roll back: point `current` at the previous folder and restart.
Database changes are additive only (`create-tables` never alters or drops), so an old release keeps working. Keep the last three releases.

## Server and laptop
| Server | Laptop only |
|---|---|
| API, website, Postgres, Redis, Caddy, the signed snapshot, public keys, account data | data ingestion, features, training, models, forward log, decision and export of the snapshot, the private signing key |

## Does 2 GB carry API, web, Postgres and Redis?
| Part | Memory | How known |
|---|---|---|
| API (one process, all its libraries loaded, idle) | 95 MB | **measured** on the Windows laptop, not Linux, no load |
| Redis | about 3 MB empty | **stated** ([Redis FAQ](https://redis.io/docs/latest/develop/get-started/faq/)) |
| Postgres 16 | 128 MB shared buffers by default ([docs](https://www.postgresql.org/docs/16/runtime-config-resource.html)); 200 to 300 MB in all | buffers **stated**; total **estimated** |
| Website (`next start`) | 150 to 300 MB | **estimated**; Next's pages give no figure |
| Caddy | about 50 MB | **estimated**; no figure published |
| Linux and Docker | 400 to 500 MB | **estimated** |
| **Running total** | **about 1.0 to 1.3 GB** | mostly estimated |

So 2 GB **probably** carries it for a few users, with little room. It is **not proven**: nothing was run on Linux or under load. The website
**build** is the risk: Next gives no memory figure, and a build on a 2 GB server may fail. With 2 GB add 2 GB of swap and expect to build
elsewhere (copying a build from the Windows laptop to Linux has not been tried).

## Hosting prices (official pages read 2026-12-22; no tax rate for India was shown)
| AWS Lightsail, Linux with public IPv4 | 2 GB | 4 GB |
|---|---|---|
| Size | 2 vCPU, 60 GB SSD | 2 vCPU, 80 GB SSD |
| Per month | US$12 | US$24 |
| Transfer (Mumbai gets half) | 3 TB (1.5) | 4 TB (2) |

[Lightsail pricing](https://aws.amazon.com/lightsail/pricing/). Snapshots US$0.05 per GB a month. Mumbai availability of each size: check at
order time. [E2E Networks](https://www.e2enetworks.com/pricing) lists no 2 or 4 GB general plan; its C3 8 GB plan is ₹3,422 a month, and its
smaller 6 GB entry showed rupee and dollar prices that do not agree, so it is not compared.

**The owner's target (2026-12-23): 4 GB, about US$24 a month (AWS Lightsail, Mumbai). Nothing is bought.** It leaves room for the website build and Postgres. Take 2 GB (US$12) only if
the saving matters more than building on the server, and measure memory before inviting users. The 16 GB server priced first is not needed.

## Owner decides
1. Size: decided, 4 GB. 2. Domain names (one for web, one for API). 3. Accounting retention years. 4. Whether to publish at
all before the legal questions in docs/product/ are answered.

## Not checked
Nothing was run on a server. Versions of Python and Node on the server must match what the tests use. `requirements/serve.txt` pulls the base
data-science packages too.
