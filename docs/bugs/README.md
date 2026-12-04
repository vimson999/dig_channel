# Bug 修复记录

本目录记录项目中真实发生并已定位处理的 bug。每条记录必须说明现象、影响、根因、解决思路、实际方案、验证方式和复发预防。

项目纪律见：[Bug 修复记录纪律](../rules/bugfix-record-discipline.md) 和 [Bug 定期回顾与复发升级纪律](../rules/bug-retrospective-discipline.md)。

复发根因登记表：[`recurrence-registry.json`](recurrence-registry.json)。正式回顾归档在 [`reviews/`](reviews/)。

2026-12-03 根治带宽打满与可切换 Redis：[Celery 心跳与 pidbox 死绑打满腾讯云出站带宽及可切换本地/云端 Redis 治理](2026-12-03-celery-heartbeat-pidbox-egress-saturation-and-switchable-redis.md)。切 SSH 隧道后 3 小时再次出现 12–43.9s/500，依次定位出单隧道拥塞、15 个 worker 缺少 `--without-heartbeat` 的 $O(N^2)$ 心跳放大（`0.8 Mbps`）、DB 8 `_kombu.binding.reply.celery.pidbox` 1,521 条死绑雪崩（每分钟 45 次 `SMEMBERS` 狂灌 `6.84 MB` 打死 1.1 Mbps 出口）以及 `stop-all-background-jobs.sh` 漏杀 `venv-3.11/bin/celery`。已开启云端 BBR、拆分 PG/Redis 双隧道、全部 19 个 worker 脚本加 `--without-heartbeat`、清理 DB 8 死绑、修复停机脚本，并落地可按机器切换的 [`../../scripts/dev/switch-redis-mode.sh`](../../scripts/dev/switch-redis-mode.sh)（6 项单测通过，MacBook Pro `DB7-9` 已切至本地 Redis，`PING 0.20 ms`，15/15 worker `inspect 162.6 ms`，云端 DB7-9 零残留）并备案至 [`../operations/REDIS_DB_ALLOCATION.md`](../operations/REDIS_DB_ALLOCATION.md)。

2026-12-02 切换常驻 SSH 隧道：[Tailscale 41641 源端口多线 NAT 粘滞触发绕美中继与常驻 SSH 隧道切换](2026-12-02-tailscale-41641-nat-pinning-ssh-tunnel-cutover.md)。11-29 与 12-02 再次因 Tailscale 退回海外 `DERP(lax/den)` 触发 PgBouncer 大量 `connect_timeout`、连接池耗空与全站 30–130s/5xx；放行云安全组 `UDP:41641` 并抓包对照确认非 41641 源端口 13/13 直达而 MacBook 固定 41641 源端口 0/18 到达（多线 NAT 粘滞/冲突）。已部署开机自启断线重连 LaunchAgent SSH 隧道（模板见 [`../operations/com.dig-ytb.tencent-ssh-tunnel.plist.example`](../operations/com.dig-ytb.tencent-ssh-tunnel.plist.example)）并安全重启整栈，实测 PG 最低 27.7ms、Redis 27.8–32.3ms、核心 API 从 35–63s 5xx 恢复至 0.46–1.0s 200；状态 `RUNTIME_REPLACED/OBSERVING`，待 24 小时自然高峰窗观察。

2026-11-30 现场排查：[Tailscale 协调连接修复与数据链路抖动](2026-11-30-tailscale-control-proxy-and-data-path-jitter.md)。修复 macOS Tailscale `UseSystemProxy` 协调服务连通性，新增只读网络健康诊断脚本并完成临时 SSH 备路初验，保留观察。

2026-11-12 修正：[MP3 新任务默认跳过封皮确认](2026-11-12-mp3-workflow-default-bypassed-cover-review.md)。上一轮误将完整视频设为默认，导致 `c50f86fc...` 自动合成；现已恢复关键帧预览默认、明示手动确认步骤，线上 HTML 和定向测试通过，待新任务后窗验收。

2026-11-11 MP3 现场跟进：[跨运行体素材路径误判与视频续跑](2026-10-27-mp3-waiting-parent-processing-orphan-requeued.md)。两条任务已产出横竖屏 H.264/AAC 成片并通过 ffprobe；同一缺文件指纹再次出现，旧运行体隔离仍 OPEN。

2026-11-02 每日复核：[数据库性能巡检](reviews/2026-11-02-db-performance-audit.md)。
慢 SQL 恶化为 22 条/59.248 秒，audio catalog 四次累计 38.203 秒且 executor 仍仅毫秒级，继续定位为
Tailscale/driver 结果接收而非索引；旧 Mac 6 个生产会话和 3 条 actor-missing 缺文件失败复发。B站三次 21173
已按真实 510.7 秒上传 P95 落地 15 分钟准入、worker 再检和提交前 5 分钟硬门槛，并标准运行替换；尚缺自然投稿
与后续完整窗，只记 OBSERVING。ZSXQ 1059、YouTube 21/56 仍 OPEN，本轮无 DDL。

2026-11-01 每日复核：[数据库性能巡检](reviews/2026-11-01-db-performance-audit.md)。
应用慢 SQL 10 条/13.170 秒，较上窗下降但自然 HTTP 仅 16 条且无 publication task，不能据此宣称全链路恢复；
真实 Watchdog SQL executor 0.014–0.243ms、Insights 32.663ms，应用却为 1.05–2.21 秒，Tailscale/driver 接收尾部
继续 OPEN。B站显式代理修复后 23/23 自然周期、161/161 请求成功，`BILIBILI-DNS-TUN` 根因达到
CLOSED/RUNTIME_ACCEPTED；YouTube 21/56 第 29 窗复发。TTS 风暴未复发但缺自然任务暴露，仍 OBSERVING。

2026-10-31 新增：[豆包 TTS 历史轮询触发音频请求风暴](2026-10-31-doubao-tts-history-audio-polling-fanout.md)。
固定窗 history 52 次触发 25 条同形慢 SQL，并扇出 890 次音频请求、862 次 404；根因为终态页无条件 5 秒
轮询、宽 JSON 传输、媒体预加载及失效资源投影。已用活动/可见/single-flight 轮询、`preload=none`、资源存在性
投影和提前释放 Session 修复并运行替换，保持 OBSERVING 等待完整后窗。

2026-10-31 每日复核：[数据库性能巡检](reviews/2026-10-31-db-performance-audit.md)。
慢 SQL 恶化到 39 条/71.738 秒，TTS 轮询为新增首要指纹；B站情报末 30/30 请求因 TUN DNS 失败，已显式接入
进程代理并运行替换。audio catalog 网络接收尾部、YouTube 21/56、ZSXQ 1059 与分布式隔离仍未闭环，无 DDL。

2026-10-30 新增：[ZSXQ 发布上传 1059 反复触发有界重试](2026-10-30-zsxq-publish-upload-1059-recurrence.md)。
单个发布任务最终完成，但仍发生 3 次 upload failure、1 次 publish retry；较上一窗 10/6/1 改善不等于根治，
有界重试只作容错，保持 OPEN/REPEATED，待 provider 现场分类与后续完整零失败窗口。

2026-10-30 每日复核：[数据库性能巡检](reviews/2026-10-30-db-performance-audit.md)。
应用慢 SQL 改善为 15 条/27.651 秒、P95 2.018 秒，但 audio catalog 仍单次 9.288 秒；同形 PgBouncer/
直连 execute/fetch 都约 9.1 秒而 executor 仅 5–6ms，根因收窄到公共 Tailscale/驱动接收链路，不支持 DDL。
YouTube 固定 21/56 第 27 窗复发，远端 MacBook 生产会话仍有 6 个；整体保持 OPEN/REPEATED。

2026-10-29 每日复核：[数据库性能巡检](reviews/2026-10-29-db-performance-audit.md)。
应用慢 SQL 29 条/67.720 秒，P95/max 恶化到 11.133/12.993 秒；audio catalog 3 次/33.761 秒，同形
executor 6.527ms，而同连接 execute/fetch 约 9 秒，根因继续位于 driver/PgBouncer/私网结果接收。YouTube
两条自然任务均 0/51，首次精确定位为 `channels/SSLError`；远端 MacBook 会话增至 7 个。无业务代码或 DDL，
整体保持 OPEN/REPEATED。

2026-10-28 新增：[YouTube 全量同步失败被泛化且异常文本可能泄露 API key](2026-10-28-youtube-api-error-reason-redaction.md)。
两条自然任务同时从局部失败恶化为 0/51，旧实现吞掉 HTTP/provider 原因；已用安全错误分类、线程隔离传播和
密钥脱敏合同修复并标准运行替换，当前只读探测恢复，仍待 00:03/01:00 自然周期和后窗验收。

2026-10-28 新增：[durable root 快照把历史去重引用误判为旧 actor](2026-10-28-db-runtime-snapshot-historical-root-false-positive.md)。
历史 dedupe 审计路径与当前实际路径共存时，旧口径同时累计 old/current；已改为互斥的 old/current/mixed/
unclassified，生产只读重放确认旧 actor 误报归零且原始 JSON 完整保留。

2026-10-28 每日复核：[数据库性能巡检](reviews/2026-10-28-db-performance-audit.md)。
应用慢 SQL 18 条/58.064 秒，数量略降但累计 +32.1%；audio catalog 4 次/37.591 秒而 executor 仅
5.864ms，继续排除索引。YouTube channel/video 同窗各 0/51 是新增 P0 外部链路故障；诊断与错误分类修复已
运行替换。远端 MacBook 生产会话仍在，整体根因不能标闭环。

2026-10-27 新增：[MP3 等待子任务被 processing orphan 修复器误重投](2026-10-27-mp3-waiting-parent-processing-orphan-requeued.md)。
三个父任务在真实 publisher 子任务仍 active 时被 Watchdog 当作 orphan 重投，随后由不同文件系统视角误报
“音频文件不存在”。已增加父子生命周期联合门禁与 repair actor 审计并安全运行替换；三条任务均完成横竖版视频，
API 与页面 3/3 成功。状态 RUNTIME_REPLACED/OBSERVING，仍待后窗复核和分布式旧运行体隔离。

2026-10-27 每日复核：[数据库性能巡检](reviews/2026-10-27-db-performance-audit.md)。
慢 SQL 恶化到 19 条/43.958 秒，P95/max 8.692/11.341 秒；audio catalog 两次自然冷建累计 20.033 秒，
同形生产 executor 仅 2.869ms，继续定位为 driver/PgBouncer/私网 fetch 而非索引。28/28 目标 durable task
均 current-root、Publisher 16/16 成功，但在线 MacBook Pro 仍有 6 个生产 DB 会话，分布式隔离保持 OPEN。
B站 upload-only 8/8 成功但一条上传有 32 个分片首试失败；YouTube 21/56 第 24 窗复发。无业务代码、DDL 或重启。

2026-10-26 每日复核：[数据库性能巡检](reviews/2026-10-26-db-performance-audit.md)。
慢 SQL 14 条/17.700 秒，数量持平、累计 -9.9%，但固定窗 HTTP 仅 15 个且主要为巡检自测。12/12 个目标
durable task 全部 old-root；Publisher 9 条中 3 失败，当前 Watchdog 重投旧根 MP3 后旧 actor 又完成原任务，
直接证明共享 DB/Redis/broker 竞态，根因继续 OPEN/REPEATED。已 TDD 修正 processing orphan actor 诊断口径并
生产只读重放，未改业务运行代码、无 DDL/重启。YouTube 21/56 第 23 窗复发；B站情报 24/24 周期全绿。

2026-10-25 每日复核：[数据库性能巡检](reviews/2026-10-25-db-performance-audit.md)。
慢 SQL 14 条/19.638 秒，较上窗数量 -50.0%、累计 -71.3%，但 HTTP 样本由 887 降至 23，audio-assets、
Publisher 和完整 ZSXQ 自然链路未捕获，不能判系统性根治。唯一目标 durable task 为 old-root MP3 workflow，
1/1 完成且旧 Mac 在任务后仍在线约 4 小时 38 分，分布式旧运行体再次自然复发。YouTube 21/56 第 22 窗失败；
B站情报 23/23 周期、161/161 请求成功。无生产代码、DDL 或重启，根因均保持 OPEN/OBSERVING。

2026-10-24 每日复核：[数据库性能巡检](reviews/2026-10-24-db-performance-audit.md)。
慢 SQL 28 条/68.434 秒，较上窗数量 +7.7%、累计 +34.1%；audio catalog 4 条/35.271 秒，次数与累计
+100%/+111.8%，executor 仍为毫秒级，故无索引 DDL。Publisher 20 条中 4 失败，日志外 actor 证据由
12/30 改善为 2/20 但仍复发。已 TDD 修复[B站失效充电档位](2026-10-23-bilibili-stale-charging-tier.md)：
在 Session 释放后、媒体上传前权威复核，失效项进入 `waiting_user_reselect`；另新增
[B站媒体分片上传耗尽有界重试](2026-10-24-bilibili-chunk-upload-retry-exhausted.md)。YouTube 21/56 第 21 窗
复发；根因项均保持 OPEN/OBSERVING，待安全运行替换、自然任务及后窗验收。

2026-10-23 每日复核：[数据库性能巡检](reviews/2026-10-23-db-performance-audit.md)。
慢 SQL 26 条/51.023 秒、数量和累计较上窗 +62.5%/+23.2%；audio catalog 2 条/16.652 秒，次数下降但
P95/max 升至 8.271/8.380 秒，executor 毫秒级，仍不支持索引。Publisher 30 条中 14 失败，日志外 actor
证据从 1/9 恶化为 12/30；旧机当前离线不能抵消固定窗复发。新增
[B站投稿复用已失效充电档位](2026-10-23-bilibili-stale-charging-tier.md)：两条 21523 的保存档位 ID 已不在
账号当前权威集合，需用户重选和执行前复核合同。YouTube 21/56 第 20 窗复发；无 DDL、无生产代码或重启。

2026-10-22 每日复核：[数据库性能巡检](reviews/2026-10-22-db-performance-audit.md)。
慢 SQL 16 条/41.431 秒，数量和累计较上窗 +23.1%/+9.9%；audio catalog 3 条/24.109 秒、P95/max
8.006/8.269 秒，而同形 executor 仅 5.182ms，继续排除盲目索引。固定窗直接捕获旧 Mac watchdog 从
`100.117.177.98` 连接生产库，Publisher 仍有 1/9 被日志外 actor 误关且素材在当前节点存在；虽较上窗
17/36 改善，根因继续 OPEN/REPEATED。YouTube 21/56 第 19 窗复发；无 DDL、无代码改动和重启。

2026-10-21 每日复核：[数据库性能巡检](reviews/2026-10-21-db-performance-audit.md)。
慢 SQL 改善为 13 条/37.683 秒，但 audio catalog P95/max 仍为 8.181 秒、executor 仅 5.182ms，网络/
driver 尾部未闭环。Publisher 20/36 失败，其中 10 条素材门禁和 7 条补传缺视频均缺 actor，文件在当前节点
17/17 存在；修正口径后 `foreign_actor_evidence=17`，较上窗 8/24 恶化。已 TDD 补齐 upload-only 终态 actor
审计并安全重启，1,740 项 unit、health、17/17 worker、Watchdog、6/6 scheduler 与重点只读 E2E 通过；
物理隔离根因仍 OPEN/REPEATED。YouTube 21/56 第 18 窗复发，B站 21173 本窗两次复发，无 DDL。

2026-10-20 每日复核：[数据库性能巡检](reviews/2026-10-20-db-performance-audit.md)。
慢 SQL 恶化为 30 条/62.847 秒、P95/max 8.421/9.808 秒，另有 1 个 PgBouncer 15 秒 query-wait；
audio catalog executor 仅 5.182ms，排除索引，本轮无 DDL。Publisher 8/24 被日志外 actor 误关：8/8 actor
缺失且所列素材在当前节点存在，新增诊断门禁生产重放 `foreign_actor_evidence=8`，分布式隔离根因继续
OPEN/REPEATED。自然 HTTP 782 个；B站 168/168 成功且尾延迟改善；YouTube channel 恶化至 43/51，固定
21/56 第 17 窗复发。

2026-10-19 每日复核：[数据库性能巡检](reviews/2026-10-19-db-performance-audit.md)。
慢 SQL 恶化为 16 条/23.116 秒、P95/max 2.170/2.292 秒，但代表 executor 仅 0.025–35.100ms，
SQL/PgBouncer 错误、锁和长 Session 均为 0，无 DDL。旧 Mac 再次完整执行 1 个 Web PDF 清洗和 1 个 ZSXQ
发布，2/2 old-root、累计 1,818.552 秒；当前业务 worker 无 task id，物理隔离根因继续
OPEN/REPEATED。B站 161/161 成功但 P95 恶化 109.1%，YouTube id21/56 第16窗复发；固定窗自然 HTTP 为 0。

2026-10-18 每日复核：[数据库性能巡检](reviews/2026-10-18-db-performance-audit.md)。
慢 SQL 改善为 6 条/8.533 秒，P95/max 2.126 秒且 SQL/PgBouncer 错误为 0；但 29/29 目标 durable task
全部为 old-root，Publisher 4/16 失败、失败率 25%，共享 DB/Redis/Celery 未隔离根因再次自然复发。已为
素材不可达终态增加 deployment/host/PID/code identity 审计，1,737 项 unit 通过并安全重启到 backend PID
14483，17/17 worker、Watchdog、6/6 scheduler 和只读 E2E 均正常；代码 RUNTIME_REPLACED，但缺自然后窗，
整体保持 OPEN/REPEATED/OBSERVING。YouTube 21/56 第15窗复发；无 DDL。

2026-10-17 每日复核：[数据库性能巡检](reviews/2026-10-17-db-performance-audit.md)。
慢 SQL 改善为 16 条/39.521 秒且 PgBouncer/SQL 错误归零；内容管线统计 14/14 成功、旧指纹与 500 归零，
达到 CLOSED/RUNTIME_ACCEPTED。纠正时区窗口后发现 Publisher 3/19 被日志外共享 actor 假判当前根素材不可达，
失败率 15.8%，分布式隔离根因继续 OPEN/REPEATED；audio catalog executor 外尾部和 YouTube 第14窗复发也未关闭。
另新增[日巡检数据库快照把本地时间误作 UTC](2026-10-17-db-runtime-snapshot-timezone-window.md)，已 TDD 修复并
完成生产只读重放；无 DDL、无常驻服务重启。

2026-10-16 每日复核：[数据库性能巡检](reviews/2026-10-16-db-performance-audit.md)。
慢 SQL 反弹至 48 条/214.443 秒，内容管线统计旧全 JSON 查询触发 6 次 PgBouncer query timeout；
投影 executor 仅 6.600ms，前端每 10 秒把重统计绑定到活动状态轮询是放大根因。已新增
[内容管线统计被活跃任务轮询放大](2026-10-16-content-pipeline-statistics-polling-query-timeout.md)，
TDD 改为活动 tick 只刷新轻量历史、转终态才刷新一次统计；静态运行态已替换，待完整后窗，未关闭。

2026-10-15 每日复核：[数据库性能巡检](reviews/2026-10-15-db-performance-audit.md)。
完整 24 小时窗慢 SQL 改善到 22 条/53.426 秒，P95/max 7.374/7.602 秒，PgBouncer 八类错误均为 0；
但 audio catalog 应用 7.1–7.6 秒而 executor 仅 4.691ms，网络/驱动尾延迟仍 OPEN。旧 MacBook Pro 的
6 个生产会话和 2/2 old-root audio transcription 再次复发；B站情报 24/24 周期、168/168 请求 DNS 失败；
YouTube id21/56 连续第12窗复发。无 DDL、无生产代码或重启，等待分布式隔离、外部链路现场证据和人工配置验收。

2026-10-14 每日复核：[数据库性能巡检](reviews/2026-10-14-db-performance-audit.md)。
慢 SQL 反弹到 147 条/405.959 秒，P95/max 8.622/18.020 秒，PgBouncer 4 个 query timeout 与 1 个
query-wait；代表 executor 仅 0.024–47.138ms，根因继续是私网/PgBouncer/driver 传输尾延迟，无 DDL。
old-root 与远端会话本窗归零但仅覆盖约 20.55h，保持 OPEN/OBSERVING；YouTube id21/56 第11窗复发，
B站情报三个周期均 0/7 DNS 失败。LaunchAgent 仍未安装，未达到真实 reboot 闭环。

2026-10-13 每日复核：[数据库性能巡检](reviews/2026-10-13-db-performance-audit.md)。
短覆盖窗慢 SQL 6 条/14.357 秒，P95/max 均 7.114 秒；主机关机阶段 Tailscale route 回退代理 TUN，
触发 5 个 PgBouncer crash/query-wait episode。已 TDD 落地协议级 boot guard 与安全启动编排，完整回归
1817 passed/7 skipped，当前栈 17/17 worker、Watchdog、6/6 scheduler ready；LaunchAgent 仍待人工安装和真实
reboot 验收。旧 MacBook Pro 当前在线并持 6 个生产会话，Publisher 25/25 old-root、9 failed，根因继续
OPEN/REPEATED/WAITING_DISTRIBUTED_ISOLATION；无 DDL。

2026-09-29 每日复核：[数据库性能巡检](reviews/2026-09-29-db-performance-audit.md)。
应用慢 SQL 恶化到 47 条/68.197 秒、P95/max 2.531/6.851 秒，但代表 executor 仅 0.024–3.656ms，
仍无 DDL 依据。Tailscale 证实同一旧 MacBook Pro 重入网换 IP；本窗 27/39 durable task 为 old-root，
旧根 Publisher 17 条中 5 条失败。已为 pending/processing repair 增加 Session 外素材可达性 fail-closed，
1722 项全量通过并最终标准重启到 backend PID 71629；代码 RUNTIME_REPLACED，但物理旧栈尚未隔离且缺自然后窗，
保持 OPEN/REPEATED/OBSERVING。YouTube id 21/56 第十窗复发；无索引 DDL。

2026-09-28 每日复核：[数据库性能巡检](reviews/2026-09-28-db-performance-audit.md)。
应用慢 SQL 回落到 6 条/8.261 秒，notification 与 topics/local 同形 executor 仅 0.034–0.257ms，继续排除
缺索引；但 2 个 PDF 清洗和 2 个 ZSXQ 发布仍 4/4 携 old checkout。远端 MacBook Pro 当前离线且连接归零，
只是正向观察，固定窗仍已复发，保持 OPEN/HOST_OFFLINE_OBSERVED/WAITING_FULL_WINDOW。日快照已 TDD 扩展为
所有 feature 的 root 归属门禁；YouTube id 21/56 第九窗复发，无 DDL。

2026-09-27 每日复核：[数据库性能巡检](reviews/2026-09-27-db-performance-audit.md)。
应用慢 SQL 恶化到 11 条/13.393 秒，P95/max 2.305 秒，但 Insights 代表 executor 仅 34.990ms，仍无
DDL 依据。首次把 old-root actor 定位到仍在线的 MacBook Pro：6 个生产库会话，且本窗 10/10 PDF
清洗/ZSXQ 发布任务携旧 checkout；保持 OPEN/ROOT_HOST_LOCATED，等待人工停旧栈或凭据/namespace 隔离。
YouTube id 21/56 第八窗复发；天然业务 HTTP 仍为 0，按未捕获报告。

2026-09-26 每日复核：[数据库性能巡检](reviews/2026-09-26-db-performance-audit.md)。
应用慢 SQL 降至 6 条/8.242 秒，六个 executor 仅 0.013–0.162ms，无 DDL 依据；但 Publisher 恶化为
19/19 old-root、7/19 失败，当前 Watchdog 重投旧根不可达素材的调用链已闭环，继续
OPEN/WAITING_DISTRIBUTED_ISOLATION。YouTube id 21/56 第七窗复发；固定窗 HTTP 0 请求按未捕获报告。

2026-09-25 每日复核：[数据库性能巡检](reviews/2026-09-25-db-performance-audit.md)。
应用慢 SQL 升至 11 条/17.970 秒，MP3 冷目录 5.692 秒而 executor 仅 2.176ms，远端尾延迟复发、无 DDL 依据；
修复了[巡检器漏计彩色请求日志](2026-09-25-db-audit-colored-request-log-omission.md)，真实回放恢复 305 请求/88 端点。
Publisher 仍有 7/16 old-root 写入，YouTube id 21/56 第六窗复发，均保持 OPEN。

2026-09-24 每日复核：[数据库性能巡检](reviews/2026-09-24-db-performance-audit.md)。
应用慢 SQL 降至 2 条/2.245 秒，executor 仅 0.048–0.117ms 且无锁、长事务或 PgBouncer 错误；
但 26 条 Publisher 全部携旧 checkout 路径，5 条写旧 reason 并换 ID 8 次，3 条因旧产物不可达失败。
分布式旧 actor 保持 OPEN/REPEATED；scheduler import-time 日志污染已安全运行替换，待完整后窗；无 DDL。

2026-09-23 每日复核：[数据库性能巡检](reviews/2026-09-23-db-performance-audit.md)。
应用慢 SQL 降至 8 条/10.887 秒，代表 executor 0.078–0.210ms 且无锁、长事务或 PgBouncer 故障；
但 12 条 Publisher 中 4 条再次写入旧 reason、累计换 ID 7 次，证实本机路径门禁假绿。
问题保持 OPEN/REPEATED，等待跨主机停旧栈或凭据/namespace 隔离；无索引 DDL。

2026-09-22 每日复核：[数据库性能巡检](reviews/2026-09-22-db-performance-audit.md)。
慢 SQL 9 条/13.349 秒，较前窗数量下降 57.1%、累计下降 56.0%；定位 Publisher P0 为旧 checkout
Celery/Watchdog 与当前项目共享 broker/DB/重复 nodename，已增加跨 checkout 冲突与 repair fail-closed 门禁并
运行替换，仍待自然任务和完整后窗。ZSXQ present-empty 与调度器测试日志污染达到 CLOSED/RUNTIME_ACCEPTED；
YouTube id 21/56 继续自然复发，人工脚本尚未执行。

2026-09-21 每日复核：[数据库性能巡检](reviews/2026-09-21-db-performance-audit.md)。
应用慢 SQL 21 条/30.339 秒，PgBouncer 六类故障与锁/长事务均为 0；新增修复
[ZSXQ 发布把明确空来源映射误作历史缺字段](2026-09-21-zsxq-explicit-empty-source-refs-legacy-fallback.md)，
代码与查询预算已验证，待安全运行替换及自然任务。Publisher 旧可见消息换 ID 语义又留审计，继续
OPEN/REPEATED；YouTube 两个失效源继续自然复发，人工脚本尚未执行。

2026-09-20 每日复核：[数据库性能巡检](reviews/2026-09-20-db-performance-audit.md)。
慢 SQL 14 条/17.058 秒，executor 代表值 0.025–35.202ms 且 PgBouncer 六类故障为 0，无索引 DDL 依据。
新增定位[两个不可用 YouTube 频道持续制造每日同步失败](2026-09-20-youtube-sync-unavailable-channels-repeat-failure.md)：
失败身份观测已 TDD 修复并安全重启，生产配置脚本待人工复核执行，根因仍 OPEN/REPEATED。

2026-09-19 每日复核：[数据库性能巡检](reviews/2026-09-19-db-performance-audit.md)。
完成慢 SQL 降至 11 条/15.149 秒，但五条 Publisher 任务反复替换投递 ID 后达到修复上限而失败，
保持 OPEN/REPEATED。独立 B站调度器 23 个真实整点恢复 6/6，外部连接断点仍 OPEN；
修复了[单测日志污染生产调度器日志](2026-09-19-scheduler-test-logs-contaminated-production.md)，待正常启动及后窗验收。

2026-09-18 每日复核：[数据库性能巡检](reviews/2026-09-18-db-performance-audit.md)。
私网路由保持正确但 01:36 再发 PgBouncer query-wait/TLS 断连；巡检补读独立调度器日志，
并修正数据库失败时错误启用已停用的 ZSXQ 全部 Tab 计划。网络根因仍 OPEN。
同窗另外登记 [B站情报 24 次整点连接失败](2026-09-18-bilibili-intelligence-hourly-connect-failure.md)
和 [B站定时上传余量耗尽](2026-09-18-bilibili-scheduled-upload-margin-expired.md)；
前者等待网络链路现场证据，后者等待工作流修复与自然上传验收，均保持 OPEN。

2026-09-16 每日复核：[数据库性能巡检](reviews/2026-09-16-db-performance-audit.md)。
主机 17:39 重启后 Tailscale 处于 `NeedsLogin`，数据库私网路由落入代理 TUN；PgBouncer 记录 2,889 次
server crash，应用整栈停机 12 小时 20 分。安全门已 fail closed，等待用户恢复 Tailscale 身份。

2026-09-15 每日复核：[数据库性能巡检](reviews/2026-09-15-db-performance-audit.md)。
应用慢 SQL 升至 132 条/223.626 秒，13:01 出现 4 个 PgBouncer query-wait episode 与 4 个应用断连；
executor、锁和 Session 证据继续排除缺索引，既有网络簇保持 OPEN/REPEATED/OBSERVING。

执行完整性检查：

```bash
./venv/bin/python scripts/dev/review_bug_records.py --strict
```

## 索引

| 日期 | Bug | 模块 | 状态 |
| --- | --- | --- | --- |
| 2026-10-24 | [每日数据库性能与错误巡检](reviews/2026-10-24-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 外部调度 / 分布式运行拓扑 | 慢 SQL 28 条/68.434 秒；audio catalog 与 foreign actor 复发；无 DDL |
| 2026-10-24 | [B站媒体分片上传耗尽有界重试](2026-10-24-bilibili-chunk-upload-retry-exhausted.md) | Publisher upload-only / B站 SDK / 网络分片 | OPEN/REPEATED；4 次有界重试生效，幂等恢复缺失 |
| 2026-10-20 | [每日数据库性能与错误巡检](reviews/2026-10-20-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 外部调度 / 分布式运行拓扑 | 慢 SQL 30 条/62.847 秒；1 个 query-wait；Publisher 8/24 foreign actor 误关；无 DDL |
| 2026-10-17 | [每日数据库性能与错误巡检](reviews/2026-10-17-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 外部调度 / 分布式运行拓扑 | 慢 SQL 16 条/39.521 秒；统计专项关闭；Publisher 3/19 假失败；无 DDL |
| 2026-10-17 | [日巡检数据库快照把本地时间误作 UTC](2026-10-17-db-runtime-snapshot-timezone-window.md) | 日巡检器 / UTC-naive 时间窗 / 验收完整性 | P0 CODE_VERIFIED/PRODUCTION_REPLAY_ACCEPTED；显式时区转换并打印 DB 边界 |
| 2026-10-16 | [每日数据库性能与错误巡检](reviews/2026-10-16-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 外部调度 / 分布式运行拓扑 | 慢 SQL 48 条/214.443 秒；统计 6 次 query timeout；轮询放大已运行替换待后窗；无 DDL |
| 2026-10-16 | [内容管线统计被活跃任务轮询放大并触发查询超时](2026-10-16-content-pipeline-statistics-polling-query-timeout.md) | 内容管线统计 / publication_tasks / PgBouncer / 前端轮询 | CLOSED/RUNTIME_ACCEPTED；完整后窗 14/14 200，旧指纹/timeout=0 |
| 2026-10-15 | [每日数据库性能与错误巡检](reviews/2026-10-15-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 外部调度 / 分布式运行拓扑 | 慢 SQL 22 条/53.426 秒；PgBouncer 错误 0；旧 Mac 会话与 old-root 复发；B站 24/24 周期失败；无 DDL |
| 2026-10-14 | [每日数据库性能与错误巡检](reviews/2026-10-14-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 外部调度 / 分布式运行拓扑 | 慢 SQL 147 条/405.959 秒；4 query timeout+1 wait；old-root=0 但仅观察窗；无 DDL |
| 2026-10-13 | [每日数据库性能与错误巡检](reviews/2026-10-13-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 分布式运行拓扑 | 慢 SQL 6 条/14.357 秒；boot guard 已验证待人工安装；Publisher 25/25 old-root、9 failed，根因仍 OPEN；无 DDL |
| 2026-09-29 | [每日数据库性能与错误巡检](reviews/2026-09-29-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 分布式运行拓扑 | 慢 SQL 47 条/68.197 秒；old-root 27/39，素材门禁已运行替换，根因仍 OPEN；无 DDL |
| 2026-09-28 | [每日数据库性能与错误巡检](reviews/2026-09-28-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 分布式运行拓扑 | 慢 SQL 6 条/8.261 秒；old-root 4/4 复发，远端当前离线待完整窗；无 DDL |
| 2026-09-27 | [每日数据库性能与错误巡检](reviews/2026-09-27-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 分布式运行拓扑 | 慢 SQL 11 条/13.393 秒；old-root 远端主机已定位，OPEN；无 DDL |
| 2026-09-27 | [远端旧运行时仍持生产数据库会话并创建 old-root 内容任务](2026-09-27-remote-old-runtime-production-db-sessions.md) | 内容清洗 / ZSXQ 发布 / PostgreSQL / Redis-Celery | P0 OPEN/REPEATED；同一主机换 IP，代码门禁已运行替换，待物理隔离与自然后窗 |
| 2026-09-26 | [每日数据库性能与错误巡检](reviews/2026-09-26-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 分布式运行拓扑 | 慢 SQL 6 条/8.242 秒；Publisher 19/19 old-root、7 failed，OPEN/REPEATED；无 DDL |
| 2026-09-25 | [每日数据库性能与错误巡检](reviews/2026-09-25-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 分布式运行拓扑 | 慢 SQL 11 条/17.970 秒；Publisher/YouTube 仍 OPEN；无 DDL |
| 2026-09-25 | [DB 巡检漏计彩色控制台请求日志](2026-09-25-db-audit-colored-request-log-omission.md) | 巡检器 / HTTP 基线 / request→SQL 关联 | PRODUCTION_REPLAY_ACCEPTED/OBSERVING；固定窗恢复 305 请求 |
| 2026-09-24 | [每日数据库性能与错误巡检](reviews/2026-09-24-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 分布式运行拓扑 | 慢 SQL 2 条/2.245 秒；Publisher 旧运行时导致 3 条资产不可达失败，OPEN/REPEATED；无 DDL |
| 2026-09-24 | [Scheduler API 导入污染生产日志](2026-09-24-scheduler-api-import-production-log-contamination.md) | scheduler/API/runner / 日志归因 / DB 巡检 | RUNTIME_REPLACED(API)/OBSERVING；backend 无 scheduler.log handler，待完整后窗 |
| 2026-09-23 | [每日数据库性能与错误巡检](reviews/2026-09-23-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 分布式运行拓扑 | 应用慢 SQL 8 条/10.887 秒；Publisher 旧 actor 再现，WAITING_DISTRIBUTED_ISOLATION；无 DDL |
| 2026-09-22 | [每日数据库性能与错误巡检](reviews/2026-09-22-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 运行拓扑 | 慢 SQL 9 条/13.349 秒；Publisher 跨 checkout 根因已修待自然后窗；ZSXQ 关闭；无 DDL |
| 2026-09-21 | [每日数据库性能与错误巡检](reviews/2026-09-21-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 独立调度器 | 慢 SQL 21 条/30.339 秒；ZSXQ present-empty 回退已修待运行；Publisher/YouTube 仍 OPEN；无 DDL |
| 2026-09-21 | [ZSXQ 发布把明确为空的来源映射误作历史缺字段](2026-09-21-zsxq-explicit-empty-source-refs-legacy-fallback.md) | ZSXQ publish / 附件状态 / publication_tasks JSON | CLOSED/RUNTIME_ACCEPTED；3 个自然任务与后续完整窗口无旧回退指纹 |
| 2026-09-20 | [每日数据库性能与错误巡检](reviews/2026-09-20-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 独立调度器 | 慢 SQL 14 条/17.058 秒；YouTube 双任务固定失败已定位，人工配置待执行；无 DDL |
| 2026-09-20 | [两个不可用 YouTube 频道持续制造每日同步失败](2026-09-20-youtube-sync-unavailable-channels-repeat-failure.md) | YouTube channel/video sync / 来源生命周期 / 通知 | OPEN/REPEATED；观测修复已运行替换，停用脚本待人工复核与自然周期 |
| 2026-09-19 | [每日数据库性能与错误巡检](reviews/2026-09-19-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 独立调度器 | 慢 SQL 11 条；Publisher 五条 queue-repair 终态失败 OPEN/REPEATED；无 DDL 证据 |
| 2026-09-19 | [单测日志污染生产 B站调度器日志](2026-09-19-scheduler-test-logs-contaminated-production.md) | B站情报 runner / 日志归因 / 巡检 | CLOSED/RUNTIME_ACCEPTED；22 个自然周期正常且无新测试 marker |
| 2026-09-18 | [每日数据库性能与错误巡检](reviews/2026-09-18-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 调度器 | 私网连接瞬断复发；配置回退修复待运行验收，网络 OPEN |
| 2026-09-18 | [数据库瞬断把已停用的 ZSXQ 全部 Tab 计划临时启用](2026-09-18-zsxq-schedule-db-error-enabled-disabled-targets.md) | ZSXQ all-tabs / scheduler / PostgreSQL | P0 CODE_VERIFIED / WAITING_RUNTIME_REPLACEMENT / OBSERVING |
| 2026-09-16 | [每日数据库性能与错误巡检](reviews/2026-09-16-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 运行拓扑 | 主机重启后 Tailscale 注销；应用停机 12:20:56，OPEN/BLOCKED_USER_AUTH |
| 2026-09-16 | [主机重启后 Tailscale 注销使数据库私网路由落入代理 TUN](2026-09-16-host-reboot-tailscale-auth-route-fallback-outage.md) | 全站 / Tailscale / 代理 TUN / PgBouncer / 启动拓扑 | P0 OPEN/BLOCKED_USER_AUTH；安全门拒绝重启，等待用户登录 |
| 2026-09-15 | [每日数据库性能与错误巡检](reviews/2026-09-15-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 索引与膨胀 | 4 个 query-wait episode 与应用断连复发；无 DDL 证据，网络 OPEN/REPEATED |
| 2026-09-14 | [每日数据库性能与错误巡检](reviews/2026-09-14-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 索引与膨胀 | 错误与 timeout 为 0；慢 SQL 24 条/35.476 秒；Publisher P0 已替换运行态待自然验收 |
| 2026-09-14 | [Publisher 上传尚在合法执行窗口时被 Watchdog 误收口](2026-09-14-publisher-upload-orphan-grace-before-execution-timeout.md) | Publisher upload-only / Watchdog / platform_upload | RUNTIME_REPLACED/OBSERVING；1675 项全量与双安全门重启通过 |
| 2026-09-13 | [每日数据库性能与错误巡检](reviews/2026-09-13-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 索引与膨胀 | 错误与 timeout 为 0；慢 SQL 14 条/26.437 秒；修复 completed+error 矛盾并完成整栈替换 |
| 2026-09-13 | [Publisher 上传成功后保留孤儿清理错误](2026-09-13-publisher-success-preserved-orphan-error.md) | Publisher upload-only / Watchdog / 终态一致性 | RUNTIME_REPLACED/OBSERVING；1674 项全量通过，待自然 upload-only 成功 |
| 2026-09-12 | [每日数据库性能与错误巡检](reviews/2026-09-12-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 索引与膨胀 | 错误与 timeout 为 0；慢 SQL 27 条/70.433 秒；无 DDL 证据；Publisher 修复已运行替换 |
| 2026-09-11 | [每日数据库性能与错误巡检](reviews/2026-09-11-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 索引与膨胀 | DB 错误为 0；慢 SQL 13 条/25.971 秒；无 DDL 证据；Publisher repair P0 已改码 |
| 2026-09-11 | [Publisher 队列修复替换仍可见消息导致任务自我饿死](2026-09-11-publisher-queue-repair-visible-message-starvation.md) | Publisher pending repair / render queue / Redis unacked | 09-27 远端 old-root 主机已定位；OPEN/REPEATED，等待人工停旧栈或凭据隔离 |
| 2026-09-10 | [每日数据库性能与错误巡检](reviews/2026-09-10-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 索引与膨胀 | 错误为 0；慢 SQL 较基线下降、较桥接窗回升；无 DDL 证据，网络继续 OPEN |
| 2026-09-10 | [DB 巡检漏报任务门禁的短暂 idle-in-transaction 观测](2026-09-10-db-audit-missed-task-guard-idle-observations.md) | DB 巡检 / runtime guard / Session | CODE_CHANGED/REPLAY_ACCEPTED；31 个短暂观测已正确汇总，待下一完整窗 |
| 2026-09-05 | [每日数据库性能与错误巡检](reviews/2026-09-05-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 索引与膨胀 | 错误为 0，但慢 SQL 总耗时升至 181.964 秒；最终代码待运行时替换，网络簇 OPEN/REPEATED/OBSERVING |
| 2026-09-03 | [每日数据库性能与错误巡检](reviews/2026-09-03-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 索引与膨胀 | 应用慢 SQL 总时长降 28.8%；两条 P0 已改码，待安全重启；网络超时 OPEN/REPEATED |
| 2026-09-03 | [后台任务完整注册 Web API 导致混版导入失败](2026-09-03-worker-app-factory-api-import-fanout.md) | Celery 全任务 / app factory / Web API import | RUNTIME_REPLACED/OBSERVING；15/15 service running，待自然任务与完整窗口 |
| 2026-09-03 | [内容管线文件哈希在数据库事务内执行](2026-09-03-content-pipeline-hash-inside-transaction.md) | 内容管线 / 文件 SHA256 / Session | RUNTIME_REPLACED/OBSERVING；worker ready，事务外哈希待自然多文件批次 |
| 2026-09-02 | [每日数据库性能与错误巡检](reviews/2026-09-02-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 索引与膨胀 | 慢 SQL 降 82%；内容去重批量放大已修并安全替换，待自然提交；网络仍 OPEN |
| 2026-09-02 | [内容管线批量去重逐文件查询与插入放大](2026-09-02-content-pipeline-dedupe-query-amplification.md) | 内容管线 / canonical asset / Web submit / PgBouncer | RUNTIME_REPLACED/OBSERVING；1 次批量查 + 1 次批量插入合同通过，待自然批次 |
| 2026-09-01 | [每日数据库性能与错误巡检](reviews/2026-09-01-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / Celery / 索引与膨胀 | 两条 P0 根因已改码并最终安全替换；通知积压自然排空，图片待自然提交与完整后窗 |
| 2026-09-01 | [文案到成片图片批量提交逐场景重复宽读与提交](2026-09-01-script-video-image-submit-query-amplification.md) | 文案到成片图片 / publication_tasks / broker | RUNTIME_REPLACED/OBSERVING；定向查询预算与故障合同通过，待自然提交和完整后窗 |
| 2026-09-01 | [长驻通知 Worker 混用新旧模块导致导入失败风暴](2026-09-01-workflow-notification-mixed-version-import-storm.md) | workflow notification / Celery / app factory / outbox | RUNTIME_REPLACED/OBSERVING；最终进程真实排空 140 条，待完整后窗 |
| 2026-08-31 | [每日数据库性能与错误巡检](reviews/2026-08-31-db-performance-audit.md) | 全站 DB / PgBouncer / 页面 API / 后台任务 | 固定窗改善但真实 query timeout 与 Tailscale 30% 丢包复发；OPEN/OBSERVING |
| 2026-08-31 | [文案到成片详情轮询重复加载子任务与父任务大 JSON](2026-08-31-script-video-detail-polling-n-plus-one.md) | 文案到成片 / publication_tasks / PgBouncer / 页面轮询 | CODE_CHANGED/AWAITING_RUNTIME；两层根因修复已通过定向合同，待最终全量、运行替换和后续窗口 |
| 2026-08-31 | [平台发布重试、取消与后台撤销跨数据库事务等待](2026-08-31-platform-publish-retry-cancel-session-lifecycle.md) | B站/抖音/视频号 / 工作流取消 / Celery control / Session | RUNTIME_REPLACED/OBSERVING；全量 revoke 守卫、304 文件 AST 门禁、1565 项完整回归与 PID4274 安全重启通过，待自然动作与 24h 后窗 |
| 2026-08-31 | [本机 ZSXQ 桥接拒绝超大表单时返回连接重置](2026-08-31-frontend-oversized-form-connection-reset.md) | frontend bridge / HTTP 413 / loopback | RUNTIME_E2E/OBSERVING；真实 HTTP 1/1 与 bridge 20/20 通过，待后续完整窗口 |
| 2026-08-31 | [报告音频 B站上传提交宽读父任务并跨文件探测持有 Session](2026-08-31-report-audio-bilibili-upload-wide-session-hold.md) | 报告音频 B站上传 / publication_tasks / Session / 文件 I/O | RUNTIME_REPLACED/OBSERVING；代码与 worker 已加载，待自然成功提交和完整 24h 后窗 |
| 2026-08-31 | [MP3 B站上传提交宽读父任务并在 broker 后二次提交](2026-08-31-mp3-bilibili-upload-wide-parent-double-commit.md) | MP3 B站上传 / publication_tasks / Session / broker | RUNTIME_REPLACED/OBSERVING；代码与 worker 已加载，待自然成功提交和完整 24h 后窗 |
| 2026-08-31 | [PDF 合并任务列表宽读与终态轮询放大数据库网络长尾](2026-08-31-pdf-merge-list-wide-polling.md) | PDF 合并工作台 / publication_tasks / PgBouncer | RUNTIME_REPLACED/OBSERVING；真实 API 与终态浏览器短窗通过，待活动任务和完整 24h 后窗 |
| 2026-08-31 | [MP3 从关键帧续跑完整视频在两次 commit 后重复整行回读](2026-08-31-mp3-continue-full-video-post-commit-reload.md) | MP3 continue/retry/regenerate / publication_tasks / broker | RUNTIME_REPLACED/OBSERVING；安全重启完成，待自然入口与 24h 后窗 |
| 2026-08-31 | [MP3 视觉素材重生成跨浏览器渲染持有 Session 并提交后整行回读](2026-08-31-mp3-artifact-regeneration-session-hold.md) | MP3 视觉素材 / Session / publication_tasks / PgBouncer | RUNTIME_REPLACED/OBSERVING；两次自然成功最大耗时较旧样本下降 80.9%，待 24h 后窗 |
| 2026-08-31 | [内容清洗在数据库重试时删除已完成工作区并整批重做](2026-08-31-content-pipeline-clean-retry-workspace-reset.md) | PDF/音频清洗 / Celery retry / durable checkpoint | RUNTIME_REPLACED/OBSERVING；新 worker ready，待自然 DB retry 后窗 |
| 2026-08-31 | [数据表页面先全量读取再用 Python 分页](2026-08-31-data-table-python-pagination-overfetch.md) | 频道数据表 / channel_data / SQL 分页 | RUNTIME_REPLACED/OBSERVING；真实 API 490 行、热态 1.02 秒，待 24h 旧指纹归零 |
| 2026-08-29 | [MP3 音频素材目录从失效附件候选反复扫描并放大远端往返](2026-08-29-mp3-audio-asset-stale-candidate-scan.md) | MP3 audio catalog / canonical source / PgBouncer | RUNTIME_REPLACED/OBSERVING；真实冷/暖/快速输入已验收，待完整 24 小时窗口 |
| 2026-08-29 | [MP3 内容流水线资产引用截断导致历史编排不可见](2026-08-29-mp3-pipeline-source-key-truncation.md) | MP3 source identity / workflow-stats / publication_tasks | RUNTIME_REPLACED/OBSERVING；历史真实页已恢复，待自然新投递与完整窗口 |
| 2026-08-29 | [知识星球发布状态同步超时污染 Session 并丢失完成通知](2026-08-29-zsxq-publish-status-timeout-poisoned-session.md) | ZSXQ publish / Session / notification | RUNTIME_REPLACED/AWAITING_REAL_TASK_ACCEPTANCE；新 worker ready，待真实发布验收 |
| 2026-08-29 | [MP3 音频素材搜索在输入法组合期间并发叠加](2026-08-29-mp3-audio-search-ime-request-overlap.md) | MP3 audio assets / IME / request single-flight | RUNTIME_REPLACED/OBSERVING；真实快速输入已无重叠，待 native IME 与完整窗口 |
| 2026-08-28 | [MP3 编排历史轮询在隐藏页和慢请求时继续触发](2026-08-28-mp3-history-polling-overlap.md) | MP3 编排列表 / Page Visibility / PgBouncer | RUNTIME_REPLACED/OBSERVING；静态资源已替换，待真实隐藏页与慢请求窗口 |
| 2026-08-27 | [PDF 目录把“已批量确认不存在”误当成“尚未查询”并逐项补查](2026-08-27-pdf-canonical-miss-n-plus-one.md) | 研报音频 / 基础文案 / Top10 / PDF canonical asset | RUNTIME_REPLACED/OBSERVING；真实 API 已验收，待完整窗口确认不复发 |
| 2026-08-26 | [MP3 手动 DS 的“起点/终点”被严格规划误拒绝](2026-08-26-mp3-direct-ds-origin-destination-parser-rejection.md) | MP3 视频编排 / 手动 DS / 时间轴与标题解析 | RUNTIME_REPLACED/OBSERVING；三条现场任务已越过原失败点，第三条已完成横竖成片，待后续窗口 |
| 2026-08-25 | [MP3 详情页隐藏发布面板扇出凭据与上传记录请求](2026-08-25-mp3-detail-hidden-publish-panel-request-fanout.md) | MP3 详情 / 平台凭据 / 隐藏发布面板 | RUNTIME_REPLACED/OBSERVING；08-26 第二 owner 竞态已替换，待真实流量窗口 |
| 2026-08-20 | [研报基础文案物料页在后台持续刷新 Celery 状态](2026-08-20-report-script-material-hidden-worker-polling.md) | 研报基础文案物料台 / Celery / Page Visibility | CLOSED；后续完整窗口无隐藏态分钟级序列 |
| 2026-08-19 | [B站情报双调度器与未变化 JSON 重写放大数据库](2026-08-19-bilibili-intelligence-duplicate-scheduler-write-amplification.md) | Bilibili intelligence / scheduler / JSON 写放大 / 索引 | RUNTIME_REPLACED/OBSERVING；09:21 真实 6/6 同步通过，待完整窗口；重复索引 DDL 未执行 |
| 2026-08-18 | [视频编辑器后台标签页持续轮询 Celery 与 Publisher](2026-08-18-video-editor-hidden-polling.md) | 视频编辑器 / Celery / Publisher / Page Visibility | CODE_CHANGED/OBSERVING；待完整窗口 hidden 验收 |
| 2026-08-18 | [Watchdog 成功修复分支未归还数据库 Session](2026-08-18-watchdog-success-session-hold.md) | Celery Watchdog / Session / publication_tasks | RUNTIME_REPLACED/OBSERVING；新进程已验收，待完整窗口 |
| 2026-08-18 | [ZSXQ Insights 冷聚合在查询后继续持有 Session](2026-08-18-zsxq-insights-session-held-after-read.md) | 生财情报台 / PgBouncer / Session | Session 边界已替换；2026-08-31 五冷 key P95 9.475 秒，网络长尾 OPEN/REPEATED |
| 2026-08-18 | [DB 巡检把托管日志中的 SQL 失败误分为临时诊断](2026-08-18-managed-sql-error-source-misclassified.md) | DB 分析器 / scheduler / PgBouncer | CODE_CHANGED/OBSERVING；回放已通过 |
| 2026-08-16 | [后台状态页持续轮询并放大 API 与数据库往返](2026-08-16-hidden-status-pages-unbounded-polling.md) | Celery Monitor / ZSXQ 系统同步 / Page Visibility / PgBouncer | CODE_CHANGED/OBSERVING；真实页面已加载，待完整窗口验收 |
| 2026-08-15 | [DB 巡检未识别 PgBouncer 路由回退与等待错误](2026-08-15-db-audit-missed-pgbouncer-route-fallback.md) | DB 巡检 / PgBouncer / Tailscale / 代理 TUN | 分析器已修复并回放验证；网络根因 OPEN/OBSERVING |
| 2026-08-14 | [研报音频 DeepSeek 结构化跨外部调用持有数据库 Session](2026-08-14-report-audio-deepseek-session-hold.md) | report audio / DeepSeek / Session / PgBouncer | RUNTIME_REPLACED/OPEN；待真实任务和完整窗口验收 |
| 2026-08-13 | [工作流通知 SMTP 断连触发同步重试风暴](2026-08-13-workflow-notification-smtp-retry-storm.md) | workflow_notify / SMTP / Celery 重试 | RUNTIME_REPLACED/OBSERVING；完整 24h 37/37 成功，待 provider 故障恢复与邮箱回执 |
| 2026-08-12 | [ZSXQ 自动发布预览跨远程上传持有数据库 Session](2026-08-12-zsxq-auto-publish-preview-session-hold.md) | ZSXQ 自动发布 / 内容流水线 / 七牛 / Session | CLOSED；29 个真实批次和下一完整窗口确认未复发 |
| 2026-08-11 | [Celery 状态接口跨 broker inspect 持有鉴权 Session](2026-08-11-celery-status-auth-session-held-across-inspect.md) | Celery 状态页 / 鉴权 / PgBouncer / Session | 并发强刷单飞已运行替换；单次 17.4 秒仍 OBSERVING |
| 2026-08-10 | [研报完整视频编排需要人工恢复与跨页面判断](2026-08-10-report-production-orchestration-manual-recovery.md) | report audio / Publisher / 方案三 / runtime guard / 工作台 | CODE_MODIFIED，等待新三 PDF 批次运行验收 |
| 2026-08-10 | [失败 SQL 耗时被错记为非 SQL Session 持有](2026-08-10-failed-sql-lifecycle-duration-misclassified.md) | database logger / Session 生命周期 / PgBouncer 归因 | 新代码已加载，等待真实失败样本校准，OBSERVING |
| 2026-08-10 | [Report audio finalization 周期 JSON 扫描与详情 N+1](2026-08-10-report-audio-finalization-json-polling-n-plus-one.md) | report audio / publication_tasks / watchdog / 详情列表 | 2026-08-14 单任务路径复发已重新修复并完成真实 API 验收，OBSERVING |
| 2026-08-09 | [ZSXQ Insights 冷查询把全量正文跨网络搬到应用](2026-08-09-zsxq-insights-cold-fulltext-transfer.md) | 生财 Insights / zsxq_topics / 网络传输 | 新代码已部署并完成真实冷/热 API 验收，OBSERVING |
| 2026-08-08 | [PostgreSQL 长连接经代理虚拟隧道反复黑洞超时](2026-08-08-postgres-tunneled-route-query-timeout.md) | 全站数据库链路 / PgBouncer / 本机代理 TUN/Tailscale | 2026-08-31 真实 20 秒 query timeout、Tailscale 30% 丢包；OPEN/REPEATED |
| 2026-08-07 | [分镜提交成功后断连被误写为失败](2026-08-07-storyboard-ambiguous-commit-false-failure.md) | 火柴人视觉视频 / PostgreSQL / 父子任务状态机 | 指定任务端到端验收完成，RUNTIME_REPLACED/OBSERVING |
| 2026-08-07 | [火柴人分镜轮询误回读任务大字段并放大网络超时](2026-08-07-visual-storyboard-wide-polling-network-timeout.md) | 火柴人视觉视频详情 / publication_tasks / PgBouncer | 新后端与真实 API 已验收，待完整窗口确认不复发 |
| 2026-08-06 | [分镜多轮回复丢失前轮内容并误报提示词改写](2026-08-06-visual-plan-multiturn-prompt-loss.md) | 火柴人视觉视频 / 标题与正文分镜 / Gemini / DS | 代码已修复，待 worker 重载及真实任务验收 |
| 2026-08-06 | [研报音频方案三在视觉资产未就绪时反复创建 Publisher 失败任务](2026-08-06-report-audio-scheme3-publisher-failure-storm.md) | 研报音频 / 方案三 / Publisher / render queue | 前置门禁已加载，待下一条真实方案三任务验收 |
| 2026-08-06 | [后端进程 bootstrap 在凭据检查后跨进程启动持有数据库 Session](2026-08-06-backend-bootstrap-credential-session-hold.md) | 后端 bootstrap / ZSXQ 配置 / 平台凭据 / Session | 新 PID 已加载并完成长持有验收，持续观察 |
| 2026-08-06 | [ZSXQ 页内主题更新与同步心跳逐条往返放大](2026-08-06-zsxq-page-update-roundtrip-amplification.md) | ZSXQ 全 tabs / zsxq_topics / zsxq_sync_runs / Session | 主题/评论页级批量已验收，继续观察远端长尾 |
| 2026-08-06 | [ZSXQ 附件下载状态逐条往返放大](2026-08-06-zsxq-attachment-state-roundtrip-amplification.md) | ZSXQ 同步 / zsxq_attachments / 下载状态 / PgBouncer | 新 worker 边界证据已验收，继续观察新增下载 |
| 2026-08-06 | [ZSXQ 工作流通知在连续事件间刷新过期 ORM](2026-08-06-zsxq-workflow-notification-expired-session.md) | ZSXQ workflow / workflow notification / zsxq_workflow_runs / Session | 新 worker 连续通知已验收，持续观察 |
| 2026-08-06 | [ZSXQ 页内评论与外链对账 N+1 持有数据库连接](2026-08-06-zsxq-page-reconciliation-n-plus-one.md) | ZSXQ 同步 / zsxq_topic_comments / external_documents / Session | 评论页级路径已验收，继续观察真实外链样本 |
| 2026-08-06 | [MP3 媒体下载在全局缓存锁等待时持有数据库 Session](2026-08-06-mp3-download-lock-session-hold.md) | MP3 媒体下载 / 状态轮询 / publication_tasks / PgBouncer | 新后端已加载，待真实并发下载验收 |
| 2026-08-06 | [火柴人图片生成在浏览器等待期间持有数据库连接](2026-08-06-stick-image-expired-orm-browser-session.md) | 火柴人视觉资产 / Gemini 浏览器 / publication_tasks / SQLAlchemy Session | 新 worker 已加载，待真实图片任务验收 |
| 2026-08-06 | [DB 巡检漏报任务门禁捕获的 idle-in-transaction 压力](2026-08-06-idle-transaction-pressure-observability-gap.md) | DB 巡检 / runtime guard / Celery / PostgreSQL Session | 分析器与只读诊断已修复，待下一完整窗口归因验收 |
| 2026-08-05 | [研报音频后台标签页轮询放大为 HTTP/SQL N+1](2026-08-05-report-audio-hidden-tab-polling-n-plus-one.md) | 研报音频列表与详情页 / publication_tasks / PgBouncer | 代码与回归完成，待下一完整窗口验收 |
| 2026-08-04 | [PostgreSQL 白名单拒绝变化后的出口 IP](2026-08-04-postgres-hba-egress-ip-outage.md) | 全站 / PgBouncer / 远端 PostgreSQL / 重启门禁 | 再次复现，等待管理员恢复 223.80.177.164 白名单 |
| 2026-08-04 | [DB 巡检遗漏当日 gzip 轮转日志](2026-08-04-db-audit-skipped-gzip-rotations.md) | DB 巡检 / API E2E / PgBouncer 统计 | 已修复并重跑完整窗口 |
| 2026-08-03 | [ZSXQ 全部 Tab 调度器重复读取远端配置](2026-08-03-zsxq-scheduler-config-polling-roundtrip.md) | ZSXQ 全部 Tab / scheduler / system_configs / PgBouncer | RUNTIME_ACCEPTED；5 分钟请求节奏闭环，网络长尾另案保持 OPEN |
| 2026-08-02 | [请求鉴权在全局守卫和路由装饰器中重复查询用户](2026-08-02-request-auth-duplicate-user-query.md) | 全站受保护页面/API / 用户鉴权 / PostgreSQL | 已完成进程重载，待真实请求定量验收 |
| 2026-07-30 | [MP3 强制重生成在延迟续跑中重复创建已完成视频](2026-07-30-mp3-force-regenerate-repeated-completed-video.md) | MP3 视频编排 / Publisher / 延迟续跑 / 重启门禁 | 已部署并完成真实幂等验收，父任务已推进竖屏 |
| 2026-07-30 | [视觉视频端到端流程停在素材就绪并误阻重启](2026-07-30-visual-ready-state-blocked-restart.md) | 火柴人视觉视频 / 自动成片 / 重启安全门禁 / 父子任务状态机 | 已部署，历史任务自动对齐和最终视频补投进行中 |
| 2026-07-29 | [方案三前置校验连带阻断横屏成片](2026-07-29-report-audio-scheme3-preflight-blocked-landscape.md) | 研报音频详情 / 横屏成片 / 方案三竖屏 / Publisher | 已修复、部署并完成现场任务补投 |
| 2026-07-29 | [PDF 证据批量选择在截图期间持有数据库事务](2026-07-29-pdf-evidence-bulk-selection-held-db-transaction.md) | PDF 证据映射 / 人工确认 / 证据截图 / 任务详情页 | 已修复、部署并完成真实任务验收 |
| 2026-07-29 | [PDF 证据输出在必填字段赋值前被自动写入](2026-07-29-pdf-evidence-output-autoflush-before-required-fields.md) | 研报转语音 / 基础文案 / PDF 证据映射 / 任务详情页 | 已修复并完成真实任务回填 |
| 2026-07-29 | [PDF 证据截图误用带水印原文件](2026-07-29-pdf-evidence-screenshot-used-watermarked-source.md) | PDF 证据映射 / 清洗产物 / 火柴人证据画面 | 已修复、迁移并完成指定真实任务回填验收 |
| 2026-07-29 | [火柴人分镜图片与整篇 WAV 仍依赖手工续跑](2026-07-29-stick-scene-media-required-manual-recovery.md) | 火柴人视觉视频 / Gemini 分镜图片 / 整篇 WAV 时间轴对齐 | 已修复、部署并完成指定真实任务验收 |
| 2026-07-29 | [研报关键帧任务被误标为视频生成完成](2026-07-29-report-audio-keyframe-stage-mislabeled-video.md) | 研报转语音详情页 / 任务流程状态 | 已修复 |
| 2026-07-29 | [ZSXQ 全部 Tab 菜单发现遇到 1059 时未重试](2026-07-29-zsxq-all-tabs-menu-1059-no-retry.md) | 生财/洪灝全部 Tab 同步 / 上游瞬时错误 | 已修复，待真实计划轮次验收 |
| 2026-07-28 | [整篇音频对齐完成后被 Web 状态缓存隐藏](2026-07-28-stick-audio-worker-state-hidden-by-web-cache.md) | 视觉视频详情 / 整篇 WAV 对齐 / 横屏合成 / 方案三竖屏 | 已修复并完成真实横屏、方案三成片验收 |
| 2026-07-28 | [PDF 证据契约被旧前端覆盖且旧格式无法验证](2026-07-28-report-pdf-evidence-contract-bypassed.md) | 研报音频 / Gemini 浏览器 / PDF 证据映射 / 视觉分镜 | 已修复并完成两份真实 PDF 横竖成片验收 |
| 2026-07-28 | [上传 PDF 字节数字段类型不一致阻断方案三](2026-07-28-report-audio-upload-pdf-bytes-type-mismatch.md) | 研报音频详情 / 视觉工作流联动 / 方案三竖屏 | 已修复，运行态验收进行中 |
| 2026-07-28 | [研报自动成片按字数估算字幕导致语音漂移](2026-07-28-report-audio-publisher-script-weight-subtitle-drift.md) | 研报转语音 / Publisher / 方案三竖屏 / 字幕与分镜 | 已修复并完成指定真实任务重新成片验收 |
| 2026-07-28 | [YouTube 频道与视频同步跨远端请求持有数据库 Session](2026-07-28-youtube-sync-held-db-session.md) | 首页频道管理 / 视频管理 / YouTube scheduler / PostgreSQL | 已修复，待首次真实执行验收 |
| 2026-07-27 | [Watchdog 停止脚本误匹配管理命令自身](2026-07-27-watchdog-stop-script-self-match.md) | Celery Watchdog / 本地运行维护脚本 | 已修复并完成进程边界回归 |
| 2026-07-27 | [Celery solo Worker 被误判卡死且 Watchdog 误报重启](2026-07-27-celery-solo-inspect-false-stuck-watchdog.md) | Celery Monitor / Watchdog / report_pdf_gemini | 已修复并完成真实运行时验收 |
| 2026-07-27 | [评论索引清理迁移被混合所有者阻断](2026-07-27-comment-cleanup-migration-mixed-index-owner.md) | Alembic / PostgreSQL 索引维护 / 后端启动门禁 | 已修复并完成真实数据库迁移验收 |
| 2026-07-27 | [方案三错误依赖完整视觉视频并重复编码](2026-07-27-scheme3-redundant-intermediate-video.md) | 研报音频 / 方案三竖屏 / 火柴人视觉工作流 / Publisher | 已修复并完成真实预览与完整成片验收 |
| 2026-07-27 | [分镜多轮 Gem 被固定总时限截断且丢失已完成回复](2026-07-27-visual-plan-multiturn-gemini-total-timeout.md) | 火柴人视觉视频 / 标题与正文分镜 / Gemini 浏览器自动化 | 已修复并完成新 worker、真实长任务和 checkpoint 续跑验收 |
| 2026-07-27 | [研报音频方案三关键帧缺失与标题契约漂移](2026-07-27-report-audio-scheme3-keyframe-title-contract.md) | 研报转语音 / 方案三关键帧 / 标题评审 / 封面工具台 | 已修复并完成真实任务、真实页面与新 worker 验收 |
| 2026-07-27 | [ZSXQ 全部 Tab 计划缺少节点通知与配置入口](2026-07-27-zsxq-all-tabs-notification-and-config-ui-gap.md) | ZSXQ 洪灝/生财全部 Tab 同步 / 工作流邮件 / 系统同步页面 | 代码与回归完成，待运行时重载与真实同步验收 |
| 2026-07-27 | [知识星球不完整 Cookie 被误报保存成功](2026-07-27-zsxq-incomplete-cookie-save-false-success.md) | 平台凭据 / ZSXQ 同步 / Cookie JSON 解析 | 代码与回归完成，待新凭据真实同步验收 |
| 2026-07-27 | [ZSXQ 调度器数据库恢复后跳过补跑](2026-07-27-zsxq-scheduler-db-recovery-skipped-catch-up.md) | ZSXQ 自动调度器 / 洪灝与生财有术全部 Tab 同步 | 代码与回归完成，待凭据更新和真实补跑 |
| 2026-07-24 | [数据库 Session 跨 Celery Broker 与远程 I/O](2026-07-24-db-session-crossed-broker-and-remote-io.md) | runtime guard / 外链文档 / Celery broker / SQLAlchemy Session | 共享防线和回归已完成，待重启后真实任务验收 |
| 2026-07-24 | [自动图片重放把已完成视频父任务降回处理中](2026-07-24-auto-image-replay-downgraded-completed-video.md) | 火柴人视觉视频 / 自动图片初始化 / 重启安全门 | 代码、回归与现场任务收口已完成，待新 worker 验收 |
| 2026-07-24 | [ZSXQ 评论重复重写与数据库连接、索引治理复发](2026-07-24-zsxq-comment-rewrite-stale-db-pool-index-sprawl.md) | ZSXQ 同步入库 / PgBouncer / PostgreSQL 重点表索引 | 代码、迁移和契约测试已落地，待数据库迁移、新 worker 与真实同步验收 |
| 2026-07-24 | [B站自动投稿后仍需手工调整双比例封皮](2026-07-24-bilibili-dual-ratio-cover-manual-crop.md) | report audio / B站自动投稿 / 双比例封皮 | 已修复并完成双比例渲染验收，待新投稿观察 |
| 2026-07-24 | [整篇 WAV 就绪后试听区仍显示无音频](2026-07-24-whole-audio-preview-placeholder-stale.md) | 火柴人视觉视频 / 视频合成 / 倍速试听 | 已修复并完成真实页面音频加载验收 |
| 2026-07-24 | [ZSXQ watchdog 误杀活动中的全部 Tab 同步](2026-07-24-zsxq-watchdog-killed-active-all-tabs-sync.md) | Celery watchdog / ZSXQ sync / Celery Monitor | 已修复并完成真实任务重投与运行时门禁验收 |
| 2026-07-24 | [Gem 分镜漏句被误判为提示词改写](2026-07-24-visual-plan-gem-gap-false-prompt-rewrite.md) | 火柴人视觉视频 / Gem 分镜解析 / DS 整理 | 已修复并完成真实任务页面复跑验收 |
| 2026-07-24 | [视觉详情把研报音频来源误当基础文案任务](2026-07-24-visual-detail-report-audio-source-misrouted.md) | report audio / 火柴人视觉视频 / 详情页 | 已修复并完成新后端进程页面验收 |
| 2026-07-23 | [研报横屏关键帧投影再次被核心写入器绕过](2026-07-23-report-audio-landscape-projection-core-writer-bypass.md) | report audio / publication_tasks / 媒体下载 | Core 写入器已修、4 条漂移已回填，待新 worker 真实任务验收 |
| 2026-07-23 | [优化视频缓存误连本机导致数据库并发回源](2026-07-23-optimized-video-redis-localhost-db-thundering-herd.md) | optimized video sync / Redis / video_data / PostgreSQL | 根因与降载防线已修，待完整重启后的真实同步观察 |
| 2026-07-22 | [ZSXQ 发布收尾逐条回写附件状态](2026-07-22-zsxq-publish-attachment-status-n-plus-one.md) | ZSXQ 发布收尾 / zsxq_attachments / PostgreSQL | 代码与查询预算测试已通过，待新 worker 和真实发布验收 |
| 2026-07-22 | [ZSXQ 已有主题无差别重写原始载荷](2026-07-22-zsxq-topic-unchanged-payload-rewrite.md) | ZSXQ 同步入库 / zsxq_topics / PostgreSQL | 代码与全量回归已通过，管理员迁移脚本已就绪，待迁移、新 worker 和真实同步验收 |
| 2026-07-22 | [PgBouncer 冷连接扩容把窄查询放大到十秒](2026-07-22-pgbouncer-cold-pool-connect-timeout.md) | PgBouncer / PostgreSQL / 研报音频媒体接口 | 迁移、完整重启和关键路径真实负载已通过，持续观察中 |
| 2026-07-22 | [终态轮询与图片孤儿修复再次放大任务表载荷](2026-07-22-terminal-polling-image-repair-payload-recurrence.md) | publication_tasks / 火柴人图片与 TTS / watchdog / ZSXQ | 全量回归通过；入库映射与过期 ORM 复发入口已修并完成托管新 PID 日志验收 |
| 2026-07-21 | [火柴人视频音频滤镜拼接语法阻断后端启动](2026-07-21-stick-video-audio-filter-syntax-startup-block.md) | 火柴人视频 / Flask 启动 / ffmpeg | 已修复并完成新 PID 启动验收 |
| 2026-07-21 | [已完成视觉方案详情重复查询远端数据库](2026-07-21-visual-plan-completed-detail-repeat-query.md) | 视觉方案 / 分镜详情 / PostgreSQL | 已部署并完成跨后端进程真实复验 |
| 2026-07-21 | [火柴人视频预检失败未关闭父任务](2026-07-21-stick-video-preflight-failure-parent-not-closed.md) | 火柴人视频 / render / 父子任务状态机 | 已修复、现场收口并部署验收 |
| 2026-07-21 | [研报子任务创建后重复回读整条 JSON 任务](2026-07-21-report-child-create-post-commit-json-reload.md) | 基础文案 / 研报音频 / Gemini / 豆包 / Publisher | 四个入口已修、全量回归并部署 |
| 2026-07-21 | [ZSXQ 集合更新缺少 JSONB 类型转换导致整轮失败](2026-07-21-zsxq-set-update-jsonb-cast-regression.md) | ZSXQ 同步 / PostgreSQL JSONB / 真实负载验收 | 第 138 轮新 worker 真实验收通过 |
| 2026-07-21 | [火柴人资产入队和媒体请求放大父任务查询](2026-07-21-stick-figure-asset-owner-query-amplification.md) | 火柴人视频 / 分镜资产 / publication_tasks | 已部署并完成 31 镜头真实页面验收 |
| 2026-07-21 | [ZSXQ schema 合并查询把 PostgreSQL 数组当字符集合](2026-07-21-zsxq-schema-array-text-misread.md) | ZSXQ workflow / scheduler / PostgreSQL 驱动 / 真实验收 | 已修复并用应用连接复现验证，待补跑失败轮次 |
| 2026-07-21 | [重启安全门无条件切换公网数据库导致无法验收](2026-07-21-restart-guard-unconditional-direct-db.md) | 完整重启 / 活动任务门禁 / PostgreSQL / PgBouncer | 代码与双分支测试已修，待真实安全重启验收 |
| 2026-07-21 | [媒体宽字段被批量 JSON 更新绕过并持续漂移](2026-07-21-media-projection-bulk-update-drift.md) | report audio / publisher / publication_tasks / 启动门禁 | 入库已修、现场已回填，待新进程真实任务验收 |
| 2026-07-21 | [ZSXQ 同步逐条点查放大远端数据库抖动](2026-07-21-zsxq-sync-point-query-amplification.md) | ZSXQ 同步 / 附件入库与下载 / PostgreSQL | 第 138 轮页面级真实负载验收通过 |
| 2026-07-21 | [Watchdog 修复事务跨外部检查与轮询重叠](2026-07-21-watchdog-repair-idle-transaction-and-poll-overlap.md) | watchdog / report-video 展示统计 / PostgreSQL / Celery / Redis | 2026-08-31 第五次复发；展示聚合已从自愈循环移除并加载 PID4810，连续 3 轮为 0，待 24h 与后续窗 |
| 2026-07-19 | [MP3 双封皮标题版本被格式标题覆盖](2026-07-19-mp3-cover-copy-variants-collapsed.md) | mp3_video_workflow / DS 标题规划 / 横屏封皮 | 代码已修复并完成回归，待新任务运行态验收 |
| 2026-07-19 | [Report audio pending 父任务不在孤儿修复范围](2026-07-19-report-audio-pending-orphan-not-repairable.md) | report_audio_workflow / watchdog / publication_tasks | 已修复并完成历史任务收口与新进程验收 |
| 2026-07-19 | [内容清洗 processing 孤儿不在自动修复范围](2026-07-19-content-clean-processing-orphan-not-repairable.md) | Content Pipeline / watchdog / 重启安全门 / ZSXQ workflow | 已修复并完成现场恢复与重启验收 |
| 2026-07-18 | [回归套件范围不足并混入真实副作用测试](2026-07-18-regression-suite-false-green-and-live-side-effects.md) | pytest / 编译 / TypeScript / 迁移与运行时验收 | 确定性门禁已通过，待生产迁移和新进程验收 |
| 2026-07-18 | [ZSXQ 发帖凭据会话跨远程等待后失效](2026-07-18-zsxq-credential-session-held-across-remote-publish.md) | ZSXQ 发帖 / 平台凭据 / DB Session | 代码已修复并回归，待新 worker 真实验收 |
| 2026-07-18 | [重启安全检查依赖已停掉的 PgBouncer](2026-07-18-restart-safety-guard-depended-on-stopped-pgbouncer.md) | 开发栈重启 / PgBouncer / 活动任务保护 | 代码已修复，待完整重启验收 |
| 2026-07-18 | [B站上传 JSON 轮询与在线 DDL 锁队列](2026-07-18-bilibili-upload-json-polling-and-online-ddl-lock-convoy.md) | MP3 / report audio / B站上传 / watchdog / PostgreSQL | 主迁移已应用；worker 遗漏已修，待增量迁移、新 PID 和真实验收 |
| 2026-07-18 | [ZSXQ 批次结果被清洗与资产扫描重复搬运](2026-07-18-zsxq-run-result-clean-handoff-payload.md) | ZSXQ / Content Pipeline / 资产扫描 / PostgreSQL | 代码已修改，待迁移与新进程真实验收 |
| 2026-07-18 | [完整重启误中断活动 render 任务](2026-07-18-full-restart-interrupted-active-render.md) | 开发栈重启 / Celery render / publisher | 代码已修改，真实阻断验收中 |
| 2026-07-18 | [任务进度 JSON 写放大与热点读 120 秒失败](2026-07-18-publication-task-progress-json-write-amplification.md) | publication_tasks / report audio / Doubao / Gemini / MP3 / PgBouncer | 主迁移后取消收口再次复发；代码已修，待增量重启与真实验收 |
| 2026-07-17 | [后台停止残留检查失败却报告已清理](2026-07-17-background-stop-residual-check-false-success.md) | 开发栈重启 / Celery / watchdog / scheduler | 已修复并完成真实重启验收 |
| 2026-07-17 | [内容清洗进度反复读取 JSON 且重试异常被调用契约覆盖](2026-07-17-content-pipeline-progress-json-and-retry-contract.md) | Content Pipeline / Celery 重试 / PostgreSQL | 已加载新 worker，待真实任务验收 |
| 2026-07-16 | [ZSXQ 任务提交后过期 ORM 触发整行大字段刷新](2026-07-16-zsxq-expired-orm-full-row-refresh.md) | ZSXQ / 内容清洗 / 研报视频 / 平台凭据 / PostgreSQL | 第 106 轮再次打开；第四轮待迁移和新进程验收 |
| 2026-07-15 | [微信大页面正文被提前截断](2026-07-15-wechat-large-html-body-truncated.md) | 关联内容中心 / 微信文章抓取 | 已修复待 worker 回放 |
| 2026-07-15 | [飞书动态文档壳层被误报为 Cookie 失效](2026-07-15-feishu-dynamic-docs-shell-misclassified-cookie-expired.md) | ZSXQ Lab / 外链文档 / 飞书抓取 | 已修复，真实 item 已回放 |
| 2026-07-15 | [ZSXQ Lab 热度排行泄漏到非前沿信息收录组](2026-07-15-zsxq-lab-hot-rank-group-scope-leak.md) | ZSXQ Lab / 热度排行 / 分组切换 | 已修复 |
| 2026-07-15 | [ZSXQ Lab 发布入口泄漏到非君君播客组](2026-07-15-zsxq-lab-publish-panel-group-scope-leak.md) | ZSXQ Lab / 发布入口 / 分组切换 | 已修复 |
| 2026-07-15 | [ZSXQ 手动同步排队状态缺少上下文](2026-07-15-zsxq-manual-sync-queue-wait-opaque.md) | ZSXQ Lab / 同步日志 / zsxq_sync 队列 | 已修复待页面验收 |
| 2026-07-15 | [MP3 竖屏信息墙误用 AI 寒暄与任务说明](2026-07-15-mp3-infographic-used-ai-preamble.md) | MP3 视频编排 / DS 规划 / 竖屏信息图 | 已修复 |
| 2026-07-14 | [ZSXQ Lab 专属组操作区泄漏到普通组](2026-07-14-zsxq-lab-special-group-controls-leaked.md) | ZSXQ Lab / 人工下载计划 / 分组切换 | 已修复 |
| 2026-07-14 | [MP3 子任务在等待终点完成却被判超时](2026-07-14-mp3-child-completed-at-wait-deadline.md) | MP3 视频编排 / publisher 父子等待 / render | 已修复，现场任务已完成收口 |
| 2026-07-13 | [MP3 publisher 子任务等待 ID 未定义](2026-07-13-mp3-publisher-child-key-undefined.md) | MP3 视频编排 / publisher 父子等待 | 已修复 |
| 2026-07-13 | [MP3 publisher 复用查询在 limit 后追加 filter](2026-07-13-mp3-publisher-reuse-filter-after-limit.md) | MP3 视频编排 / publisher 资产复用 | 已修复 |
| 2026-07-13 | [MP3 数据库瞬时断连被写成父任务永久失败](2026-07-13-mp3-db-disconnect-marked-parent-failed.md) | MP3 视频编排 / runtime guard / publisher | 2026-07-30 再次打开；代码已修复，待运行验收 |
| 2026-07-13 | [MP3 热路径继续批量读取任务 JSON](2026-07-13-mp3-hot-path-json-payload-regression.md) | MP3 API/worker / publisher reuse / watchdog | 已修复待 SQL 与重启验收 |
| 2026-07-13 | [基础文案任务缺少 Gemini 阈值函数导致批量失败](2026-07-13-report-script-material-missing-gemini-threshold-helper.md) | report script material / Gemini 缓存 | 已修复 |
| 2026-07-11 | [后端重启误把旧监听进程判定为启动成功](2026-07-11-backend-restart-accepted-stale-listener.md) | Flask backend / restart scripts / Celery bootstrap | 已修复待真实重启验收 |
| 2026-07-11 | [MP3 父任务等待状态误占容量导致死锁](2026-07-11-mp3-parent-wait-state-capacity-deadlock.md) | MP3 视频编排 / publisher / runtime guard | 已修复 |
| 2026-07-10 | [研报音频方案二完整合成缺少 B站封皮](2026-07-10-report-audio-scheme2-bilibili-cover-missing.md) | report audio / publisher / 方案二视觉资产 | 已修复 |
| 2026-07-10 | [Publisher 封面浏览器缺少进程级硬超时](2026-07-10-publisher-cover-browser-no-hard-timeout.md) | publisher / Playwright / render worker | 已修复待进程重载 |
| 2026-07-10 | [研报音频 B站封皮未提升为正式资产](2026-07-10-report-audio-bilibili-cover-not-promoted.md) | report audio detail / B站上传 / artifact projection | 已修复 |
| 2026-07-10 | [Celery 停止脚本误杀控制进程](2026-07-10-celery-stop-script-killed-controller.md) | Celery restart / report audio / Doubao TTS | 已修复 |
| 2026-07-10 | [研报音频列表大载荷与父编排重复数据库往返](2026-07-10-report-audio-projection-and-parent-roundtrips.md) | report audio / Doubao / publisher / PostgreSQL | 已部署待验收 |
| 2026-07-10 | [知识星球同步绑定已删除凭据后无法自动切换](2026-07-10-zsxq-sync-stale-credential-binding.md) | ZSXQ system sync / platform credential / scheduler preflight | 已修复 |
| 2026-07-10 | [研报音频 Gemini 完成后快照被父任务提交过期](2026-07-10-report-audio-gemini-completed-snapshot-expired.md) | report audio workflow / Gemini child wait / SQLAlchemy session | 已修复 |
| 2026-07-10 | [已完成研报任务的竖屏后补被自动收口](2026-07-10-report-audio-vertical-backfill-auto-canceled.md) | report audio / vertical backfill / publisher repair | 已修复 |
| 2026-07-10 | [研报音频已完成父任务被延迟消息再次执行](2026-07-10-report-audio-completed-parent-redelivered.md) | report audio workflow / delayed retry / idempotency | 已修复 |
| 2026-07-10 | [研报音频 TTS 缓存扫描 500 条完整大 JSON](2026-07-10-report-audio-tts-cache-full-json-scan.md) | report audio workflow / doubao cache / PostgreSQL | 已修复 |
| 2026-07-10 | [研报音频 Gemini 等待续跑读取 detached 子任务 ID](2026-07-10-report-audio-gemini-defer-detached-id.md) | report audio workflow / Gemini wait / SQLAlchemy session | 已修复 |
| 2026-07-09 | [Report Audio TTS 文案混入分段结构标签](2026-07-09-report-audio-tts-section-outline-labels.md) | report_audio_workflow / report_script_material_workflow / DeepSeek normalizer / 详情页 | 已修复 |
| 2026-07-09 | [Report Script Material 结构化器超时且无重试](2026-07-09-report-script-material-normalizer-timeout-no-retry.md) | report_script_material_workflow / DeepSeek normalizer / Gemini 子任务续跑 | 已修复 |
| 2026-07-07 | [MP3 封面后台渲染被外部 CDN 阻塞超时](2026-07-07-mp3-cover-render-cdn-timeout.md) | MP3 视频编排 / 四张封皮背景图生成 / Playwright 后台渲染 | RUNTIME_REPLACED/OBSERVING；11-10 真实重做成功，待后续窗口确认未复发 |
| 2026-07-07 | [MP3 视频合成 1.2 倍速未真正生效](2026-07-07-mp3-video-audio-speed-not-applied.md) | MP3 视频编排 / publisher 音频预处理 / 横竖屏视频合成 | 已修复 |
| 2026-07-07 | [平台上传 worker 重启导致 B站上传任务假运行](2026-07-07-platform-upload-worker-restart-orphan.md) | MP3 详情页 B站上传 / platform_upload / publisher queue repair | 已修复 |
| 2026-07-07 | [平台上传误用 render 合成队列](2026-07-07-platform-upload-used-render-queue.md) | B站/YouTube 上传 / publisher / Celery 队列 | 已修复 |
| 2026-07-07 | [MP3 详情页 DS 清洗误报未识别时间戳](2026-07-07-mp3-detail-ds-cleaning-false-missing-timestamp.md) | mp3-video-workflow-detail / DS 返回值展示 | 已修复 |
| 2026-07-07 | [MP3 手动 DS 返回值不完整仍生成垃圾封面和视频](2026-07-07-mp3-invalid-ds-response-generated-garbage-assets.md) | mp3_video_workflow / 手动 DS 返回值 / IMA 全文 DS / 视觉资产 | 已修复 |
| 2026-07-07 | [MP3 B站后投上传被误取消且标题混入占位模板](2026-07-07-mp3-bilibili-upload-canceled-and-dirty-title.md) | mp3 detail / B站上传 / publisher cleanup / DS 标题清洗 | 已修复 |
| 2026-07-07 | [MP3 详情页 B站上传记录停留在排队中](2026-07-07-mp3-detail-bilibili-upload-status-stale.md) | mp3-video-workflow-detail / B站上传子任务 / publisher | 已修复 |
| 2026-07-07 | [MP3 视频文件已生成但父编排仍显示运行中](2026-07-07-mp3-video-publisher-file-done-parent-waiting.md) | mp3_video_workflow / publisher / render worker | 已修复，当前任务已完成收口 |
| 2026-07-03 | [知识星球工作流入队失败与同步 orphan running](2026-07-03-zsxq-workflow-queue-failure-and-sync-orphan.md) | zsxq workflow / zsxq sync / scheduler / SQLAlchemy session | 已修复，当前阻塞已释放 |
| 2026-07-02 | [研报视频关键帧渲染误用占位段落名](2026-07-02-report-video-keyframe-placeholder-labels.md) | report video / keyframe preview / preview clip renderer | 已修复 |
| 2026-07-02 | [Report Script Material 任务达到修复上限后仍 pending](2026-07-02-report-script-material-orphan-pending-after-repair-limit.md) | report_script_material_workflow / celery watchdog / queue repair | 已修复，5 个历史任务已完成 |
| 2026-07-02 | [历史文件清理重复调度器覆盖执行结果](2026-07-02-content-retention-duplicate-scheduler-overwrote-result.md) | content retention cleanup scheduler / runtime status / email notification | 已修复 |
| 2026-06-29 | [Celery worker 假活但不消费队列](2026-06-29-celery-worker-fake-alive-backlog-not-consuming.md) | celery watchdog / report audio workflow / Redis broker | 已修复 |
| 2026-06-29 | [研报音频豆包分段失败记录后访问 detached 子任务](2026-06-29-report-audio-doubao-child-detached-after-failure-record.md) | report audio workflow / doubao browser tts / SQLAlchemy session | 已修复 |
| 2026-06-29 | [飞书 Cookie 函数已存在但旧 Celery worker 仍导入失败](2026-06-29-feishu-cookie-import-stale-celery-workers.md) | Celery worker / external documents / platform credentials | 2026-08-11 同类共享导入混版再次打开，OBSERVING |
| 2026-06-26 | [独立豆包朗读短音频失败后没有自动重试](2026-06-26-doubao-standalone-short-audio-no-auto-retry.md) | doubao browser tts / 测试页 / Celery worker | 已修复 |
| 2026-06-26 | [研报音频 publisher 子任务已完成但父任务仍等待](2026-06-26-report-audio-publisher-child-completed-parent-waiting.md) | report audio workflow / publisher child wait / SQLAlchemy session | 已修复 |
| 2026-06-26 | [豆包朗读 processing 子任务卡死导致父编排无限等待](2026-06-26-doubao-browser-tts-stale-processing-child.md) | report audio workflow / doubao browser tts / celery worker | 已修复 |
| 2026-06-26 | [研报音频编排已生成竖屏视频但列表仍显示补生成](2026-06-26-report-audio-vertical-video-download-missing.md) | report audio workflow / publisher / frontend task list | 已修复 |
| 2026-06-26 | [研报转语音忽略基础文案缓存导致重复跑 Gemini](2026-06-26-report-audio-ignored-script-material-cache.md) | report audio workflow / script material / gemini browser | 已修复 |
| 2026-06-24 | [Watchdog 误杀活跃 render 任务](2026-06-24-watchdog-killed-active-render-tasks.md) | celery watchdog / publisher / render worker | 已修复 |
| 2026-06-24 | [Publisher processing 孤儿任务占满并发槽位](2026-06-24-publisher-processing-orphan-capacity-block.md) | publisher / render worker / celery watchdog | 已修复 |
| 2026-06-24 | [Top10 总编辑失败后父任务因 PendingRollbackError 未收口](2026-06-24-report-top10-failure-marker-pending-rollback.md) | report top10 workflow / database session | 已修复 |
| 2026-06-24 | [Content Pipeline 过期大文件因父目录 mtime 较新未被清理](2026-06-24-content-retention-batch-file-mtime-gap.md) | content retention cleanup | 已修复 |
| 2026-06-24 | [Top10 任务详情轮询闪烁且单篇素材无法查看返回值](2026-06-24-report-top10-detail-flicker-and-missing-item-detail.md) | report top10 workflow / frontend detail | 已修复 |
| 2026-06-24 | [编排续跑接口超时但实际成功导致前端误报失败](2026-06-24-workflow-retry-api-timeout-false-failure.md) | workflow retry / celery broker / frontend | 已修复 |
| 2026-06-24 | [Top10 单篇 Gemini 子任务缺少外层重试](2026-06-24-report-top10-gemini-child-no-retry.md) | report top10 workflow / gemini browser | 已修复 |
| 2026-06-24 | [Top10 总编辑输入过大导致 Gemini 未真正提交](2026-06-24-report-top10-editor-prompt-too-large.md) | report top10 workflow / gemini browser / database hot path | 已修复 |
| 2026-06-24 | [Top10 总编辑返回占位符导致最终口播稿不完整](2026-06-24-report-top10-final-script-placeholder.md) | report top10 workflow / result assembly | 已修复 |
| 2026-06-24 | [Top10 详情接口返回 raw 大字段导致超时](2026-06-24-report-top10-detail-raw-result-timeout.md) | report top10 workflow / API payload | 已修复 |
| 2026-06-24 | [Celery Watchdog 留下 idle in transaction 连接](2026-06-24-watchdog-idle-in-transaction.md) | celery watchdog / database session | 已修复 |
| 2026-06-24 | [知识星球同步下载期间持有 DB session](2026-06-24-zsxq-sync-download-held-db-session.md) | zsxq sync / database session / attachment download | 已修复 |
| 2026-06-24 | [知识星球同步下载后数据库服务端断开导致整轮失败](2026-06-24-zsxq-sync-db-connection-closed-mid-download.md) | zsxq sync / database | 已接入瞬断重试 |
| 2026-06-23 | [知识星球编排业务任务卡住但 Celery 消息不可见](2026-06-23-zsxq-workflow-stale-celery-message.md) | zsxq workflow / content pipeline / publish | 已接入自动 repair |
| 2026-06-23 | [父编排终态后强绑定子任务仍保持 active](2026-06-23-publisher-child-left-active-after-parent-canceled.md) | 工作流父子状态 / publisher / 豆包 / Gemini / celery monitor | 已扩为统一收口矩阵并完成现场清理 |
| 2026-06-23 | [知识星球系统同步计划未随本地重启启动](2026-06-23-zsxq-system-scheduler-not-autostarted.md) | zsxq scheduler | 已修复 |
| 2026-06-23 | [任务准入保护把排队容量误收窄为运行并发](2026-06-23-task-admission-backlog-limit.md) | runtime guard | 已修复 |
| 2026-06-23 | [研报音频编排历史列表 15 秒超时](2026-06-23-report-audio-history-timeout-large-result.md) | report audio workflow | 已修复 |
| 2026-06-23 | [研报音频本地兜底混入 Gemini 包装文案](2026-06-23-report-audio-local-fallback-gemini-artifact.md) | report audio workflow | 已修复 |
| 2026-06-23 | [MP3 视频编排父任务长等待 render 子任务](2026-06-23-mp3-video-parent-long-wait.md) | mp3 video workflow | 已优化 |
| 2026-06-23 | [研报音频编排父任务等待子任务后访问 detached ORM 对象](2026-06-23-report-audio-detached-session.md) | report audio workflow | 已修复 |

## 新增记录模板

```markdown
# YYYY-MM-DD Bug 标题

## 基本信息

- 状态：
- 严重级别：
- 影响模块：
- 首次发现：
- 修复提交：
- 根因分类：
- 复发键：
- 是否复发：首次 / 第 N 次
- 关联记录：
- 防线层级：local_patch / shared_guardrail / contract_test / observability

## 现象

## 影响

## 根因

## 解决思路

## 实际方案

## 验证

## 复发预防

## 后续事项
```
