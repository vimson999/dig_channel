# 2026-12-03 Celery 心跳与 pidbox 死绑打满腾讯云出站带宽及可切换本地/云端 Redis 治理

## 基本信息

- 日期：2026-12-03（Asia/Shanghai）
- 状态：RUNTIME_REPLACED / OBSERVING（代码、开关工具、本机切换与全链路验收均已完成；待 24 小时自然负载观察及 Mac mini 同步切换）
- 严重级别：P0
- 影响模块：全站 API / Redis / 全部 Celery Worker / Watchdog / SSH 隧道 / 整栈停止脚本
- 首次发现：2026-12-02 17:15（切换常驻 SSH 隧道后不足 3 小时，接口再次劣化至 `12–43.9 s` 并报 500）
- 修复提交：见本次提交（`scripts/dev/run-celery*.sh`、`scripts/dev/stop-all-background-jobs.sh`、`scripts/dev/switch-redis-mode.sh`、`scripts/dev/switch_redis_mode.py`、`tests/unit/test_switch_redis_mode.py` 及运维/故障文档）
- 根因分类：公网小带宽出口争抢、单 TCP 隧道队头阻塞、Celery `worker.heartbeat` $O(N^2)$ Pub/Sub 放大、Kombu `_kombu.binding.reply.celery.pidbox` 死绑雪崩、`stop-all-background-jobs.sh` 漏匹配 `venv-3.11/bin/celery`
- 复发键：`DB-SESSION-LIFECYCLE`
- 是否复发：是（紧接 `2026-12-02-tailscale-41641-nat-pinning-ssh-tunnel-cutover.md` 之后的第二层传输拥塞根因）
- 关联记录：`2026-12-02-tailscale-41641-nat-pinning-ssh-tunnel-cutover.md`、`2026-11-30-tailscale-control-proxy-and-data-path-jitter.md`、`docs/operations/REDIS_DB_ALLOCATION.md`
- 防线层级：runtime_topology / shared_guardrail / contract_test / operational_guardrail / observability

## 现象

1. **2026-12-02 17:15（单 SSH 隧道复发）**：
   - 切换常驻 SSH 隧道仅 2.9 小时后，本地接口再次飙升至 `12–43.9 s` 并出现 500。
   - 远端 `121.4.126.31` `ss -tin` 显示单一 `cubic` SSH 隧道累计出站 **`429 MB`**（其中 PostgreSQL 仅 `5.4 MB`，其余几乎全为 Redis DB 8），拥塞窗口坍塌至 `cwnd=2`、重传率 **`13.1%`**。
2. **2026-12-02 17:46（拆双隧道 + 启用 TCP BBR 后仍拥塞）**：
   - 远端启用 `TCP BBR + fq` 并将 PG（`:15432`）与 Redis（`:16379`）拆分为两条独立 SSH 隧道后，Redis 隧道在 `172 s` 内仍暴涨 `16.14 MB`（`~0.79 Mbps`），重传 **`14.1%`**，`redis PING` 4/4 超时，API `15 s` 报 500。
3. **2026-12-02 17:56（全部 15 个 worker 加上 `--without-heartbeat` 后仍出现周期突发）**：
   - DB 8 `worker.heartbeat` 已确认降至 **0 条/5s**，但 Redis 隧道每隔 60s 仍出现 `94.2 KB/s` 突发、`Send-Q` 暴涨至 `956 KB`、丢包 `20.9%`，15 条 Redis worker 连接每分钟同步增加 `~457.7 KB` 出站。
4. **2026-12-03 17:44（切本地 Redis 后发现 5 个旧 worker 未切换）**：
   - `restart-dev-stack.sh` 执行后仅 `10/15` 个 worker 连上本地 Redis DB 8，另有 5 个由 `venv-3.11/bin/celery` 拉起的旧 worker（`render`、`report_audio_workflow`、`report_script_material_workflow`、`report_top10_workflow`、`workflow_notify`）被 `stop-all-background-jobs.sh` 漏杀。

## 影响

- 腾讯云 CVM（`121.4.126.31`）公网出站带宽上限约 `1–2 Mbps`；纯空闲状态下的 Celery 心跳与 `pidbox` 垃圾流量即可持续打满出口，直接拖慢共享同一公网出口的 PostgreSQL 查询，引发全站接口 10–43 秒长尾和 500。
- `stop-all-background-jobs.sh` 漏杀 `venv-3.11/bin/celery` 会导致切环境/换参数重启后旧 worker 静默残留在旧配置或旧 Broker 上。

## 根因

由五层叠加因素共同导致：

1. **单隧道共享拥塞窗口**：PostgreSQL 与高噪声 Redis 共用同一条 `cubic` SSH TCP 连接，84 条 Redis socket 丢包直接把 6 条 PG 连接的 `cwnd` 打成 2。
2. **Celery `worker.heartbeat` $O(N^2)$ Pub/Sub 放大**：本机 15 个 worker 未带 `--without-heartbeat`，每 5 秒发送 30 条 `/8.celeryev/worker.heartbeat`，被 Redis Pub/Sub 扇出给 15 个 `psub=1` 订阅者（约 `0.75–0.90 Mbps`），叠加 `mac-mini` DB 5 另一份 `~0.4–0.8 Mbps` 心跳直接撞穿腾讯云 `1–2 Mbps` 出口墙。经代码审计确认 `celery_monitor.py` 与 `celery_watchdog_loop.py` 均不依赖 Celery `worker.heartbeat` 事件。
3. **Redis DB 8 `_kombu.binding.reply.celery.pidbox` 死绑雪崩（正反馈死循环）**：
   - `scripts/dev/celery_watchdog_loop.py` 每 60s 调用 `src/backend/apis/v1/celery_monitor.py:_inspect_tasks_by_queue()`，并发发出 **3 路** `control.inspect(timeout=1.2)`（`active` / `reserved` / `scheduled`）。
   - 网络抖动/超时/休眠断连时，Kombu `after_reply_message_received -> SREM _kombu.binding.reply.celery.pidbox` 失败，DB 8 累积了 **`1,521` 条死 UUID（单次 `SMEMBERS` 约 `152 KB`）** 和 **`4,508` 个永不过期（`ttl=-1`）的 `*.reply.celery.pidbox` 列表**。
   - 每次 watchdog 触发，15 worker × 3 并发广播 = **45 次同时 `SMEMBERS`**，每分钟凭空向 `1.1 Mbps` 管道狂灌 **`6.84 MB`**，耗时约 50 秒才排空，进而诱发下一次 `inspect()` 超时继续泄漏（每轮再涨 `+3`）。
4. **开发机 Redis 放云端无收益却背负公网风险**：按 `docs/operations/REDIS_DB_ALLOCATION.md`，三台机器本就按 `DB1-3` / `DB4-6` / `DB7-9` 完全隔离、互不跨机共享 Redis，且 `celery_config.py` 配置 `task_ignore_result=True`、业务真相源全部在 PostgreSQL。
5. **`stop-all-background-jobs.sh` 路径匹配过窄**：兜底逻辑硬编码 `project "/venv/bin/celery"` 且未加 `ps -ww`，漏掉了以 `venv-3.11/bin/celery` 运行的 5 个 worker。

## 解决思路

1. **云端网络与隧道隔离**：腾讯云 CVM 持久化开启 `TCP BBR + fq`；将 SSH 隧道拆分为互不干扰的两条——常驻 PostgreSQL 隧道（`:15432`）与可选 Redis 隧道（`:16379`）。
2. **源头消灭无用流量**：全部 19 个 `scripts/dev/run-celery*.sh` 统一追加 `--without-heartbeat`；仅清理本机独占云端 DB 8 的 1,521 条死绑与 4,508 个过期 `*.reply.celery.pidbox`（不动 DB 0–6 与真实队列）。
3. **做成按机器可切换的 `local` / `cloud` Redis 架构**：
   - **PostgreSQL 严格保持共用腾讯云不动**；
   - 新增 `scripts/dev/switch-redis-mode.sh`（+ `switch_redis_mode.py` + 单元测试），支持 MacBook Pro（`DB7-9`）与 Mac mini（`DB4-6`）各自一键在本地 Homebrew Redis（`127.0.0.1:6379`）与云端 Redis 间切换；
   - 本地模式保留各机器既有三库编号（`7/8/9` 或 `4/5/6`），默认禁止 `DB0` 以保护 `local_snapshot_cache.py` 占用的本地 `127.0.0.1:6379/0`；切换前自动校验目标 `PING`、检查旧 Broker 业务队列积压、0600 备份 `.env`、按需启停 `:16379` Redis 隧道（并硬拦截绝不停止 PG 隧道）。
4. **修复整栈停机漏杀**：修正 `scripts/dev/stop-all-background-jobs.sh` 使用 `ps -ww` 与 `/venv[^/ ]*/bin/celery` 正则，确保任意 venv 命名的 worker 均能干净重启。

## 实际方案

1. **腾讯云服务器调优（`121.4.126.31`）**：
   - 写入 `/etc/modules-load.d/tcp_bbr.conf` 与 `/etc/sysctl.d/99-tcp-bbr.conf`（`net.core.default_qdisc = fq`、`net.ipv4.tcp_congestion_control = bbr`）并生效。
   - 清理云端 Redis DB 8 中 `1,521` 条 `_kombu.binding.reply.celery.pidbox` 死绑与 `4,508` 个过期 `*.reply.celery.pidbox`（`DBSIZE: 4,528 -> 19`）。
2. **代码与脚本改动**：
   - 全部 19 个 `scripts/dev/run-celery*.sh` 添加 `--without-heartbeat`。
   - 新增 `scripts/dev/switch_redis_mode.py`、`scripts/dev/switch-redis-mode.sh` 及 6 项单测 `tests/unit/test_switch_redis_mode.py`。
   - 修复 `scripts/dev/stop-all-background-jobs.sh`、`scripts/dev/stop-celery.sh`、`scripts/dev/stop-celery-report-audio-workflow.sh`、`scripts/dev/stop-celery-doubao-browser-tts.sh`（统一使用 `ps -ww` + `/venv[^/ ]*/bin/celery`）。
   - 修复 `scripts/dev/check-boot-runtime-dependencies.py`（`_is_private_ip` 排除回环地址，仅在存在非回环私网端点时校验 Tailscale 与 `utun*`，兼容本地 Redis + SSH 隧道及混合模式，补齐 `tests/unit/test_boot_runtime_guard.py` 8 项单测与现场 `EXIT=0` 验收）。
3. **本机 MacBook Pro 切换至 `local` Redis**：
   - `.env` 配置 `REDIS_CLOUD_LAUNCHD_LABEL=com.dig-ytb.tencent-redis-ssh-tunnel`，执行 `./scripts/dev/switch-redis-mode.sh local --force --restart`（先核实旧 DB 8 唯一排队项 `report_pdf_gemini=1` 为 `2026-09-12` 历史 `failed` 任务 `b4747af7...`）。
   - 自动停止多余 `:16379` Redis 隧道并将该 plist 的 `RunAtLoad` 改为 `false`；PostgreSQL `:15432` 隧道与 PgBouncer `:6432` 保持常驻。
4. **运维文档备案**：
   - 更新 `docs/operations/REDIS_DB_ALLOCATION.md`（并同步 CVM 镜像 `/srv/ops/REDIS_DB_ALLOCATION.md`）、`scripts/dev/README.md`、`docs/operations/com.dig-ytb.tencent-ssh-tunnel.plist.example`，新增 `docs/operations/com.dig-ytb.tencent-redis-ssh-tunnel.plist.example`。

## 验证

1. **云端模式修复后实测（切本地之前，证明云端模式本身也已恢复可用）**：
   - DB 8 `worker.heartbeat`：`30 条/5s -> 0 条/5s`；DB 8 `DBSIZE`：`4,528 -> 19`。
   - Redis 隧道流量：`94–96 KB/s`（`14.1–20.9%` 丢包、`Send-Q 956 KB`）降至 **`0.95 KB/s`（降 99%）/`Send-Q=0`**；CVM `eth0 TX` 从 `1.13 Mbps` 降至 `0.40 Mbps`。
   - 休眠唤醒后 6 个核心 API 100% HTTP 200（`92–397 ms`），Redis `PING` `25.4–62.7 ms`，PG `SELECT 1` `67.8–223.4 ms`。
2. **单元测试与语法检查**：
   - `bash -n scripts/dev/run-celery*.sh scripts/dev/switch-redis-mode.sh scripts/dev/stop-all-background-jobs.sh` 全部通过。
   - `./venv-3.11/bin/pytest -v tests/unit/test_switch_redis_mode.py`：**6/6 PASSED**（覆盖隧道端口识别、Mac mini / MacBook Pro 三库自动推导、`DB0` 保护、旧队列拦截与 `--force`、`local <-> cloud` 往返、PG 隧道保护）。
3. **本机切换至 `local` Redis 后全链路实测**：
   - `restart-dev-stack.sh` 成功捕获并清理全部 5 个 `venv-3.11/bin/celery` 残留进程，重新拉起 Flask PID `8197` 与 `15/15` 个 `--without-heartbeat` worker。
   - 本地 `127.0.0.1:6379` 稳态：`db0=28 keys`（`local_snapshot_cache` 零冲突），`db7/db8` 正常，`PING` 最低 **`0.20 ms`**。
   - **`celery_app.control.inspect(timeout=1.5, limit=15).active()`**：**`15/15` worker 在 `162.6 ms` 内全部回复**（对比云端 `3,886 ms` 提速 24 倍），`_kombu.binding.reply.celery.pidbox = 0`。
   - 远端 `121.4.126.31` 实测 `remote_db789_clients = 0`，本机 `:16379` 与 `100.92.99.39` 活跃连接均为 `0`。
   - 6 个核心 Flask API 全部 HTTP 200（`/health` `49 ms`，业务接口 `442 ms–1.03 s`）。

## 复发预防

- **架构解耦**：开发机默认用本机 Redis（`7/8/9` 或 `4/5/6`），云端 `1–2 Mbps` 公网出口专供 PostgreSQL 业务流量；需要云端 Redis 时一行 `./scripts/dev/switch-redis-mode.sh cloud --restart` 即可切回。
- **脚本与单测防线**：`tests/unit/test_switch_redis_mode.py` 锁定 `DB0` 保护、隧道端口分类、队列积压拦截与 PG 隧道禁停契约；`stop-all-background-jobs.sh` 覆盖任意 `venv*` 路径防止旧 worker 残留；19 个启动脚本永久携带 `--without-heartbeat`。
- **运维备案**：`docs/operations/REDIS_DB_ALLOCATION.md` 与 `scripts/dev/README.md` 已完整记录三机分配表、切换命令与 Mac mini 切换步骤。

## 后续事项

- 在 **Mac mini**（`DB4-6`）执行 `git pull` 并按 `docs/operations/REDIS_DB_ALLOCATION.md` 切换至本地 Redis（或至少重启生效 `--without-heartbeat` 并清理云端 `DB5` 中 21,000+ 个历史 `*.reply.celery.pidbox`），进一步释放 CVM `eth0` 上剩余的 `~0.4 Mbps` 带宽。
- 可选增强：若后续长期使用 `cloud` 模式，可在 `celery_monitor.py` 增加对 `_kombu.binding.reply.celery.pidbox` 超过阈值时的自动巡检清理，彻底杜绝异常断连长期积累。
