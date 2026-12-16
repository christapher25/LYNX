# R23-0c security review (LEAD)

Head SHA: 97affc6 (row23/redis-port)
Result: CLEAR.

- **Change:** one line in docker-compose.yml, `"127.0.0.1:${REDIS_HOST_PORT:-6379}:6379"`. The host IP stays a literal prefix, so the variable cannot move the bind address. config._port_env also validates the value as 1..65535.
- **Verified with the real compose binary** (`~/.docker/cli-plugins/docker-compose.exe config`, dummy env files, nothing started):
  - unset: host_ip 127.0.0.1, published 6379, target 6379;
  - REDIS_HOST_PORT=6380: host_ip 127.0.0.1, published 6380, target 6379.
- **The invariant edit** (test_R23_0a_dev_safety) asserts the exact new string, still with 127.0.0.1. The new tests check that every published port of every service starts with 127.0.0.1. That is not a weakening.
