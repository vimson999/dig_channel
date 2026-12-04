# Redis Logical Database Allocation & Local/Cloud Switchable Architecture

Status: active infrastructure contract

Effective date: 2026-09-01 (updated 2026-12-03 for per-machine local/cloud switchable Redis)

Cloud Redis host: DIG production server (CVM), accessed via SSH tunnel (`127.0.0.1:16379`) or Tailscale private path (`100.92.99.39:6379`)

Local Redis host (dev Macs): machine-local Homebrew Redis (`127.0.0.1:6379`)

Canonical repository path: `docs/operations/REDIS_DB_ALLOCATION.md`

This document defines ownership of Redis logical databases across DIG and BOT,
plus the per-machine `local` / `cloud` switchable mode for development Macs. It
contains no password, ACL token, or complete connection URL.

## Allocation

Redis is configured with 16 logical databases, numbered `0` through `15`.
Database numbers `16` and above are invalid and must not be used.

| Redis DBs | Owner and environment | Cache/application state | Celery broker | Celery result backend | Recommended mode & current state |
| --- | --- | --- | --- | --- | --- |
| `DB0` | Infrastructure reserve / local snapshot cache | - | - | - | Cloud: reserved (do not allocate). Local Mac: reserved by `local_snapshot_cache` (`127.0.0.1:6379/0`). |
| `DB1-3` | DIG production (CVM) | `DB1` | `DB2` | `DB3` | Active on CVM (`127.0.0.1:6379`) |
| `DB4-6` | DIG development, **Mac mini** | `DB4` | `DB5` | `DB6` | Switchable `local` / `cloud` (currently cloud via Tailscale; recommended to switch to `local` or apply `--without-heartbeat` + pidbox cleanup) |
| `DB7-9` | DIG development, **MacBook Pro / Mac Pro** | `DB7` | `DB8` | `DB9` | Active in **`local`** mode (`127.0.0.1:6379/{7,8,9}`), switchable on demand to `cloud` (`127.0.0.1:16379/{7,8,9}`) |
| `DB10-12` | BOT production | `DB10` | `DB11` | `DB12` | Reserved; production service not active |
| `DB13-15` | BOT development, Mac mini | `DB13` | `DB14` | `DB15` | Active |

## Three-database contract

Every environment owns exactly three adjacent logical databases:

1. First database (`REDIS_APP_DB`): `REDIS_URL`, `RATELIMIT_STORAGE_URL`, `REPORT_VIDEO_PARSE_REDIS_URL` (and `CACHE_REDIS_URL` when present).
2. Second database (`REDIS_BROKER_DB`): `CELERY_BROKER_URL`.
3. Third database (`REDIS_RESULT_DB`): `CELERY_RESULT_BACKEND`.

Producers and consumers for one environment must use the same broker and result
backend. Different projects or development machines must never share a Celery
broker database, even when queue names currently differ.

## Per-Machine Local / Cloud Switchable Mode (Dev Macs)

Because PostgreSQL is the single source of truth for business state
(`task_ignore_result=True` in `src/backend/celery_config.py`) and each dev Mac
already owns an isolated Redis DB triad, keeping dev Mac Redis on the cloud CVM
provides no cross-machine coordination while consuming the CVM's `1–2 Mbps`
public egress cap (especially under Celery heartbeats or `pidbox` fan-out).

Use `scripts/dev/switch-redis-mode.sh` to toggle **only Redis** between `local`
and `cloud` without ever modifying `DATABASE_URL` or `DIRECT_DATABASE_URL`
(PostgreSQL stays shared on the cloud CVM via PgBouncer + SSH tunnel `:15432`):

```bash
# 1. Inspect current mode, dual-endpoint latency, and broker queue backlog
./scripts/dev/switch-redis-mode.sh status

# 2. Switch to machine-local Redis (127.0.0.1:6379) and restart stack
./scripts/dev/switch-redis-mode.sh local --restart

# 3. Switch back to remote cloud Redis and restart stack
./scripts/dev/switch-redis-mode.sh cloud --restart
```

### Why local mode preserves each machine's DB triad (`7/8/9` or `4/5/6`)

- `src/backend/services/local_snapshot_cache.py` and `zsxq_analysis_service.py`
  already default to local `redis://127.0.0.1:6379/0`.
- Keeping **MacBook Pro on `7/8/9`** and **Mac mini on `4/5/6`** in both
  `local` and `cloud` modes avoids colliding with local `DB0` and eliminates
  mental DB-number remapping when toggling modes.
- `switch-redis-mode.sh` rejects `DB0` by default (`--allow-db0` required to
  override) and blocks mode switches if the outgoing broker DB has pending
  business queues (`--force` required to override after confirming items are
  stale/drained).

### Machine-Specific `.env` Profile Fields (Gitignored)

Each Mac keeps its own `.env` (never committed to Git). On first switch from
`cloud -> local`, `switch-redis-mode.sh` automatically captures the existing
cloud base URL and DB triad into `.env`:

| Field | MacBook Pro (`DB7-9`) | Mac mini (`DB4-6`) |
| --- | --- | --- |
| `REDIS_MODE` | `local` (default) or `cloud` | `local` or `cloud` |
| `REDIS_LOCAL_BASE_URL` | `redis://127.0.0.1:6379` | `redis://127.0.0.1:6379` |
| `REDIS_CLOUD_BASE_URL` | `redis://:<pass>@127.0.0.1:16379` (SSH tunnel) | `redis://:<pass>@100.92.99.39:6379` (Tailscale or SSH tunnel) |
| `REDIS_APP_DB` / `REDIS_BROKER_DB` / `REDIS_RESULT_DB` | `7` / `8` / `9` | `4` / `5` / `6` |
| `REDIS_CLOUD_LAUNCHD_LABEL` | `com.dig-ytb.tencent-redis-ssh-tunnel` | *(unset, unless using a dedicated Redis tunnel)* |

Tunnel behavior on MacBook Pro when `REDIS_CLOUD_LAUNCHD_LABEL` is set:
- `local --restart`: restarts Flask/Celery onto local `127.0.0.1:6379`, then
  automatically stops the redundant `:16379` Redis SSH tunnel (while **never**
  touching the `:15432` PostgreSQL SSH tunnel `com.dig-ytb.tencent-ssh-tunnel`).
- `cloud --restart`: automatically bootstraps/kickstarts `:16379`, waits for
  `PING`, updates `.env`, and restarts the stack.

### Mac mini Cutover Checklist

When ready to pull onto **Mac mini** (`DB4-6`):

1. `git pull` to get `--without-heartbeat` on all `scripts/dev/run-celery*.sh`,
   the `stop-all-background-jobs.sh` `venv-*` fix, and `switch-redis-mode.sh`.
2. Ensure local Homebrew Redis is running (`brew services start redis`, verify
   `redis-cli -h 127.0.0.1 -p 6379 PING`).
3. Run `./scripts/dev/switch-redis-mode.sh status` to inspect `DB5` backlog and
   `pidbox` residue.
4. Run `./scripts/dev/switch-redis-mode.sh local --restart` (auto-saves
   Mac mini's existing `100.92.99.39:6379` cloud URL into `REDIS_CLOUD_BASE_URL`
   and keeps `DB4/5/6`).
5. Optional: once `DB5` has `0` active clients on CVM, unlink historical stale
   `*.reply.celery.pidbox` lists in CVM `DB5`.

## Change rules

1. Update this document before assigning or moving a Redis database.
2. Back up the Redis RDB and affected environment files before a cutover
   (`switch-redis-mode.sh` automatically saves `0600` backups under
   `runtime/config-backups/redis-mode-<timestamp>/.env.bak`).
3. Stop schedulers and producers before moving queued broker data.
4. Change cache, broker, and result URLs as one operation, then restart both the
   API and every worker for that environment.
5. Verify a Redis `PING`, a real Celery round trip (`control.inspect().active()`),
   API health, and the Redis client database numbers before deleting old keys.
6. Keep credentials only in protected environment/secret files. Never add them
   to this document or Git.
7. Do not increase Redis's `databases` setting merely to avoid defining
   ownership. Revisit the architecture if all five three-database groups become
   active and another isolated environment is required.
8. All Celery worker launcher scripts (`scripts/dev/run-celery*.sh`) must retain
   `--without-heartbeat` so switching to `cloud` mode never reintroduces
   `O(N^2)` Pub/Sub heartbeat storms over public egress.

## Operational checks

These checks must not print credentials:

```bash
# Quick local/cloud mode status + latency + broker backlog
./scripts/dev/switch-redis-mode.sh status

# Direct Redis inspection (CVM or local)
redis-cli --user <acl-user> --askpass INFO keyspace
redis-cli --user <acl-user> --askpass CLIENT LIST
```

For `CLIENT LIST`, group the `db=` values and confirm that each process connects
only to its allocated databases. Empty result-backend databases are normal when
no task result is currently retained.

## Rollback point

The migration rollback RDB created before the original layout was applied is
stored on the production server under:

```text
/srv/migration-backups/redis-layout/redis_pre_layout_20260901_103549.rdb
```

Restoring it is an incident action: stop all Redis clients first and preserve
the current RDB before rollback.

## Mirrors

- Operations workspace: `deploy/REDIS_DB_ALLOCATION.md`
- Production server: `/srv/ops/REDIS_DB_ALLOCATION.md`

The repository copy is authoritative. Mirrors are for operational discovery and
must be refreshed after the repository document changes.
