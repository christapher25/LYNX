# R23-0c dev report (DEV-A)
Branch row23/redis-port from main 562095f. Tests first (528d8b7), then the change (97affc6).
- docker-compose.yml: Redis publishes `127.0.0.1:${REDIS_HOST_PORT:-6379}:6379`. Nothing else changed.
- tests/test_R23-0c_redis_port.py (10 tests): the mapping references REDIS_HOST_PORT with default 6379; expanded values for unset, empty, 6380 and 16379; every published port of every service binds 127.0.0.1 for several values; the container side stays 6379 and postgres and neo4j are unchanged.
- Mutant (fixed 6379): fails 3 tests. Restored.
- Disclosed correction to an older test: tests/invariants/test_R23_0a_dev_safety.py asserted the literal `127.0.0.1:6379:6379` for Redis; the pre-commit invariant suite blocked the first attempt. It now asserts the variable form.
- Docker is not installed here, so interpolation is expanded in Python (as in test_R23_0a_tester.py); `docker compose config` was not run.
