# 2026-12-02 Tailscale 41641 源端口多线 NAT 粘滞触发绕美中继与常驻 SSH 隧道切换

## 基本信息

- 日期：2026-12-02（Asia/Shanghai）
- 状态：RUNTIME_REPLACED / OBSERVING（已切换至常驻 SSH 隧道并通过全链路即时验收，待完整 24 小时自然负载后窗观察）
- 严重级别：P0
- 影响模块：全站 API / PgBouncer / PostgreSQL / Redis / 全部 Celery Worker / Watchdog / 调度器
- 首次发现：2026-11-29 18:42 用户报障“系统又巨慢”，2026-12-02 13:46 再次全线劣化复发
- 修复提交：见本次 docs/ops 记录提交（无产品业务代码改动；仅运行配置与本机 LaunchAgent 调整）
- 根因分类：多线负载均衡出口 NAT 漂移、Tailscale 固定源端口 41641 会话粘滞/冲突、云安全组缺少 UDP 41641 入站规则、海外 DERP 中继高延迟丢包
- 复发键：`DB-SESSION-LIFECYCLE`
- 是否复发：是（继 2026-08-08、2026-09-16、2026-11-30 之后再次出现数据库/Redis 传输链路长尾与超时）
- 关联记录：`2026-11-30-tailscale-control-proxy-and-data-path-jitter.md`、`2026-09-16-host-reboot-tailscale-auth-route-fallback-outage.md`、`2026-08-08-postgres-tunneled-route-query-timeout.md`
- 防线层级：runtime_topology / operational_guardrail / observability

## 现象

1. **2026-11-29 18:42–20:02**：
   - `pgbouncer.log` 显示 `10-24 ~ 11-21` 及 `11-23` 正常期 `query_p50` 为 `40~76 ms`；自 `11-24 08:00` 起反复跃升至 `1.0~3.5 s`，`11-29 19:00` 档出现 `696` 次 `connect_timeout`，`query_p50` 达 `7.3~8.0 s`。
   - Tailscale 到 `vm-0-15-ubuntu (100.92.99.39)` 退回美国洛杉矶 `relay "lax"`，ICMP ping 达 `4,271 ms`（50% 丢包），远端 Redis `PING` 首次 8 秒超时、后续 `6.5~13.0 s`。
   - Web API 普遍耗时 `32~63 s` 并伴随大量 500（`chart-data`、`charging-dashboard`、`channels/categories`、`data/table`）。
   - `21:22` 切换出口至联通（`112.224.9.30`）后短时恢复 `direct 121.4.126.31:41641`（`64 ms`），但未根治。

2. **2026-12-02 13:46 复发**：
   - 早上 `06:00~07:00` `query_p50` 为 `86~103 ms`、`0` 超时；`07:09:25` 之后直连中断，`08:00` 起跃升至 `1,004 ms`，`13:00` 档不到 50 分钟出现 `124` 次 `connect_timeout` 与 `12` 次 `query_timeout`，`query_p50 = 2,797 ms`。
   - Tailscale 退回美国丹佛 `relay "den"`，`tailscale ping -c 3 100.92.99.39` 3/3 全部超时。
   - PgBouncer `SHOW SERVERS` 显示 6 条后端热连接全部断开（`sv_active=0, sv_idle=0, sv_used=0`，仅 1 条卡在 `state=new, local_addr=(bad-af)`）。
   - 业务接口全线卡顿并大面积报错：`POST /api/mp3-video-workflows/jobs/.../bilibili-upload` `500 (130.4 s)`、`GET /api/bilibili-publish/charging-options` `502 (54.7~117.8 s)`、`GET /api/bilibili-publish/seasons` `502 (29.5~78.4 s)`。

## 影响

- 全站 Web 查询、B站投稿/充电看板、Celery 队列消费与 Watchdog 巡检共享远端 PostgreSQL 与 Redis，传输链路退化直接导致页面 30~130 秒无响应或 500/502。
- 远端 PostgreSQL `pg_stat_activity` 实测空闲（`load = 0.00`、0 锁等待），本机 CPU 85%+ 空闲、Clash Verge `tun.enable: false`（`proxy_tun_fallback = 0`）；故障边界 100% 位于 Tailscale 数据面传输链路。

## 根因

通过本机与远端 `121.4.126.31` 同步 `tcpdump` 对照实验，确认由三层因素叠加造成：

1. **云安全组缺少入站 `UDP:41641` 规则**：
   - Ubuntu 主机内 `iptables` `ts-input` 链虽已放行 `udp --dport 41641`，但腾讯云控制台安全组入站规则最初未放行 `UDP:41641`（仅开放有限 TCP 端口），导致对称 NAT 客户端主动向 `121.4.126.31:41641` 发起的入站探测在云边被丢弃。
2. **本机所在网络为多线负载均衡 + 对称 NAT**：
   - 本地 TP-LINK 路由器（`192.168.1.1`，WAN `10.22.51.180`）上游存在移动/联通/电信多公网出口漂移（同一时刻实测到 `60.233.21.10`、`58.56.65.244`、`120.221.100.x`、`120.221.12.x`、`113.128.205.165`），且 `MappingVariesByDestIP: true`。
   - 远端服务器向 MacBook 上报的 STUN 移动/电信端点反向打洞全部被对称 NAT 丢弃。
3. **Tailscale 固定源端口 `41641` 会话粘滞/冲突（放行安全组后仍无法直连的决定性原因）**：
   - 在腾讯云安全组第 1 条新增 `0.0.0.0/0 | UDP:41641 | 允许` 后，以本机非 `41641` 源端口（`41642~41651`，包含 124 字节 `TS💬` Disco 格式报文）发送 13 个 UDP 探测包：**13/13 全部 0 丢包直达远端 `eth0`**（经 `60.233.21.10`，~30 ms）。
   - 然而本机 Tailscale 固定绑定 `udp4 *.41641` 发出 18 个 Disco UDP 包（本机 `magicsock_disco_send_udp` +18、`send_udp_error` +0），远端 `eth0` 收到 **`0` 个**；同局域网 `mac-mini (192.168.1.103)` 已持续占用到 `121.4.126.31:41641` 的直连（`60.233.21.10:7486`），MacBook 的 `41641 -> 41641` 五元组自 `07:09:25` 后在本地/上游 NAT 中死锁，且 `tailscale debug rebind` 不更换源端口。
   - 对比同时刻本机直连 `121.4.126.31:22` 的 TCP 建连仅 **`29.9~35.2 ms`**、0% 丢包。

## 解决思路

- 已完成腾讯云安全组 `UDP:41641` 入站放行作为基础修复，但受限于多线负载均衡与 Tailscale 固定端口 `41641` 粘滞，纯靠 Tailscale UDP 直连在当前办公/多线环境下仍会周期性掉回海外 DERP（`lax / den`）。
- 延续 `2026-11-30` 备路方案的验证结论，采用**方案 A：本机 `launchd` 常驻自动重连 SSH 加密隧道**，直接复用稳定 `30 ms` 的国内 TCP 22 链路，将远端服务器本机监听的 PostgreSQL（`127.0.0.1:5432`）与 Redis（`127.0.0.1:6379`）映射到本地专用非冲突端口（`127.0.0.1:15432` 与 `127.0.0.1:16379`），继续保留 PgBouncer 池化层与 Redis DB7/8/9 分库隔离，彻底绕开 Tailscale UDP 打洞与海外中继抖动。
- 排除方案：不开放公网 `5432/6379` 直连；不修改产品业务逻辑或盲目放大超时；不改动 `mac-mini` 的 DB4-6 与网络拓扑。

## 实际方案

1. **云端安全组加固（用户操作）**：
   - 在腾讯云上海实例 `121.4.126.31` 安全组入站规则顶部新增：`来源 0.0.0.0/0`、`协议端口 UDP:41641`、`策略 允许`。
2. **本机常驻 SSH 隧道 LaunchAgent**：
   - 将密钥持久化复制至 `~/.ssh/dig_ytb_tencent_key`（权限 `0600`，避免临时目录清理影响隧道；仓库不提交任何私钥）。
   - 部署 `~/Library/LaunchAgents/com.dig-ytb.tencent-ssh-tunnel.plist`（脱敏模板已沉淀至 `docs/operations/com.dig-ytb.tencent-ssh-tunnel.plist.example`）：
     - `RunAtLoad=true`、`KeepAlive=true`、`ThrottleInterval=3`
     - `ExitOnForwardFailure=yes`、`ServerAliveInterval=15`、`ServerAliveCountMax=3`、`TCPKeepAlive=yes`、`IdentitiesOnly=yes`、`BatchMode=yes`
     - 本地转发：`-L 127.0.0.1:15432:127.0.0.1:5432` 与 `-L 127.0.0.1:16379:127.0.0.1:6379`
     - 运行日志输出至 `logs/ssh_tunnel.log`
3. **本机配置备份与切换**：
   - 备份原 `.env` 与 `runtime/pgbouncer/pgbouncer.ini` 至 `runtime/config-backups/20261202-ssh-tunnel/`（权限 `0600`）。
   - 更新 `.env` 中 6 项远端地址（保持全部密码、库名与 Redis DB7/8/9 不变）：
     - `DIRECT_DATABASE_URL`：`100.92.99.39:5432` → `127.0.0.1:15432`
     - `REDIS_URL` / `RATELIMIT_STORAGE_URL` / `REPORT_VIDEO_PARSE_REDIS_URL` / `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND`：`100.92.99.39:6379` → `127.0.0.1:16379`
   - 执行 `scripts/dev/run-local-pgbouncer.sh` 重新生成 `pgbouncer.ini` 并对 `show_ytb_data` 执行 `RECONNECT`。
4. **安全重启整栈**：
   - 执行 `scripts/dev/restart-dev-stack.sh`；首次安全门检测到运行中任务 `ce65e27e`（`content_audio_clean`）并等待其自然完成（`completed / 100%`）；其子任务 `f537fbac`（`zsxq_clean_output_publish`）在队列冻结期间仅处于待消费态，核实无 worker 正在执行后完成整栈重启，拉起 Flask 后端（PID `48617`）及全部 Celery worker 与调度器，且 `f537fbac` 已自动消费完成（`completed / 100%`）。

## 验证

1. **隧道与并发基准测试（切换前）**：
   - LaunchAgent `com.dig-ytb.tencent-ssh-tunnel` 状态 `running`（PID `46879`），监听 `127.0.0.1:15432` 与 `127.0.0.1:16379`。
   - 经隧道直连 PostgreSQL `show_ytb_data`（`publication_tasks` 15,708 行）：10 次 `SELECT 1` 最低 **`27.7 ms`**；12 并发冷建连+查询 12/12 全部成功（`552~661 ms`）。
   - 经隧道直连 Redis DB7/8/9：`PING` 稳定 **`27.8 ~ 32.3 ms`**（对比切换前 `TimeoutError` / `11.5 s`）。
2. **整栈重启与 PgBouncer 池验收（切换后）**：
   - `scripts/dev/check-runtime-redis.py`：`✅ Redis 运行依赖预检通过`。
   - `scripts/dev/check-runtime-schema.py`：`OK: runtime schema contract 20260724_comment_hash_indexes is complete`。
   - PgBouncer `SHOW SERVERS`：6/6 条后端热连接全部为 `addr=127.0.0.1, port=15432`，`cl_waiting=0`，`close_needed=0`，0 条残留 `100.92.99.39`；5 次 `SELECT 1` 为 **`118.6 ~ 310.5 ms`**。
   - 15+ 个新启动 Celery worker 日志确认均已连接 `redis://:**@127.0.0.1:16379/8`。
3. **真实业务接口实测对比**：
   - `GET /health`：`200` / **`31.9 ms`**
   - `GET /api/v1/channels/categories`：`200` / **`464 ms`**（切换前 10.0 s 报 500）
   - `GET /api/v1/data/chart-data?chart_type=revenue&time_range=7&group=daily`：`200` / **`663 ms`**（切换前 32~42.5 s 频发 500）
   - `GET /api/v1/rankings/all`：`200` / **`995 ms`**（切换前 35.7~63.6 s）
   - `GET /api/v1/bilibili-intelligence/charging-dashboard?days=31`：`200` / **`992 ms`**（切换前 35.7~45.2 s 全 500）

## 复发预防

- **自动拉起与断线自愈**：LaunchAgent 配置 `RunAtLoad=true`、`KeepAlive=true`、`ServerAliveInterval=15`、`ServerAliveCountMax=3`、`ExitOnForwardFailure=yes`，Wi-Fi 切换或休眠唤醒后最长 45 秒内探测断链并在 3 秒内自动重连，不再依赖 Tailscale UDP 打洞或海外 DERP。
- **模板沉淀**：新增脱敏模板 `docs/operations/com.dig-ytb.tencent-ssh-tunnel.plist.example`，便于在其他开发机或重装后快速复用。
- **回滚路径**：保留 `runtime/config-backups/20261202-ssh-tunnel/.env.bak` 与 `pgbouncer.ini.bak`；如需切回 Tailscale，停止 LaunchAgent（`launchctl bootout gui/$(id -u)/com.dig-ytb.tencent-ssh-tunnel`）、还原 `.env` 并执行 `scripts/dev/run-local-pgbouncer.sh` 及 `scripts/dev/restart-dev-stack.sh` 即可。

## 后续事项

- 观察完整 24 小时自然业务窗口（覆盖次日 `08:00~19:00` 多线高峰时段），在 `logs/pgbouncer.log`、`logs/slow_query.log`、`logs/ssh_tunnel.log` 中确认 `connect_timeout / query_timeout / query_wait_timeout` 及 5xx 归零后，再评估将本记录从 `OBSERVING` 推进验收。
- 注意 `scripts/dev/check-boot-runtime-dependencies.py` 当前硬编码校验私网主机路由走 `utun*`；日常使用 `scripts/dev/restart-dev-stack.sh` 不受影响，若后续要启用开机整栈自启脚本 `scripts/dev/start-dev-stack-after-boot.sh`，需同步扩展该门禁以兼容 `127.0.0.1:15432/16379` 本地 SSH 隧道模式。
