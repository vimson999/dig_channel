# Development Scripts

This directory holds local development entrypoints for the frontend, backend, Celery worker, and scheduler.

Run them from the project root or by path, for example `./scripts/dev/run-backend.sh`.

Full local restart:

- `./scripts/dev/restart-dev-stack.sh` 先停止 Flask 后端，再停止所有 Celery worker、Watchdog 和计划任务，最后以 detached 方式后台启动后端；旧 `5001` 监听未释放会硬失败，启动成功前还会确认监听 PID 就是本次新进程。后端启动后默认补齐所有 Celery worker、Watchdog，并按 `BACKEND_PROCESS_BOOTSTRAP_SCHEDULERS` 启动托管计划任务（默认 `zsxq_auto,content_retention`）
- `./scripts/dev/stop-backend.sh` 只停止本地 Flask 后端，默认端口 `5001`
- `./scripts/dev/stop-all-background-jobs.sh` 只停止 Celery worker、Watchdog 和计划任务，不停止 Flask 后端

Redis local / cloud switchable mode (per-machine, PostgreSQL untouched):

- `./scripts/dev/switch-redis-mode.sh status` 查看当前 Redis 模式（`local` / `cloud`）、双端 `PING` 延迟、脱敏 URL 与当前 Broker 业务队列及 `pidbox` 残留统计
- `./scripts/dev/switch-redis-mode.sh local --restart` 将 5 项 Redis 配置切至本机 `127.0.0.1:6379` 并重启整栈（保持各机器专属三库组：MacBook Pro `7/8/9`、Mac mini `4/5/6`，避开 `local_snapshot_cache` 占用的本地 `db0`）；若 `.env` 配了 `REDIS_CLOUD_LAUNCHD_LABEL`，重启后自动停用多余的 `:16379` Redis 隧道（绝不动 `:15432` PostgreSQL 隧道）
- `./scripts/dev/switch-redis-mode.sh cloud --restart` 自动确保远端 Redis 隧道连通并切回云端 Redis 重启整栈；首次从云端切本地会自动把当前云端地址保存到 `.env` 的 `REDIS_CLOUD_BASE_URL`
- 切前若旧 Broker 仍有非空业务队列会默认拦截，确认无在途任务或历史废弃任务后可加 `--force`；完整契约与 Mac mini 切换步骤见 [`../../docs/operations/REDIS_DB_ALLOCATION.md`](../../docs/operations/REDIS_DB_ALLOCATION.md)
- 所有 `scripts/dev/run-celery*.sh` 必须保留 `--without-heartbeat`，避免云端模式下 `O(N^2)` 心跳风暴打满公网出口

Host reboot recovery:

- `./scripts/dev/check-boot-runtime-dependencies.py` 在主机启动后对所有 PostgreSQL / Redis 端点执行认证后的 `SELECT 1` 与 `PING` 协议级 readiness 探测；若存在非回环私网端点（如 Tailscale `100.92.99.39`）还会验证 Tailscale 在线且路由走 `utun*`（拒绝 `198.18.0.1` 代理 TUN），纯回环 SSH 隧道 / 本地 Redis 模式自动跳过无意义的 `utun*` 校验；任一条件失败即返回 3，且不输出凭据
- `./scripts/dev/start-dev-stack-after-boot.sh` 等待上述依赖，通过后启动 PgBouncer、执行不可中断任务安全门，再以前台方式启动后端；后端按默认清单补齐 7 类 worker、Watchdog 和 scheduler。健康后端已存在时脚本幂等退出
- [`../../docs/operations/com.dig-ytb.dev-stack.plist.example`](../../docs/operations/com.dig-ytb.dev-stack.plist.example) 是可审计的 LaunchAgent 模板。它属于主机登录配置，必须人工复制到 `~/Library/LaunchAgents/com.dig-ytb.dev-stack.plist` 并用 `launchctl bootstrap gui/$(id -u) ...` 启用；自动巡检不得无人值守安装

For ZSXQ scheduler lifecycle:

- `./scripts/dev/run-zsxq-auto-scheduler.sh` 启动 `run_zsxq_auto_scheduler.py`
- `./scripts/dev/stop-zsxq-auto-scheduler.sh` 停止对应进程（优先读 pid 文件，兜底清理残留）
- `./scripts/dev/run-zsxq-auto-publish-scheduler.sh` 启动 `run_zsxq_auto_publish_scheduler.py`
- `./scripts/dev/stop-zsxq-auto-publish-scheduler.sh` 停止自动发帖调度器

Content pipeline worker:

- `./scripts/dev/run-celery-content-pipeline.sh` 启动 `content_pipeline` 队列，负责 PDF 清洗引擎适配与文件搬运
- `./scripts/dev/stop-celery-content-pipeline.sh` 停止 `content_pipeline` 队列

MP3 video workflow worker:

- `./scripts/dev/run-celery-mp3-video-workflow.sh` 启动 `mp3_video_workflow` 队列，负责已同步 MP3 到 Gemini 信息图与横竖屏视频编排
- `./scripts/dev/stop-celery-mp3-video-workflow.sh` 停止 `mp3_video_workflow` 队列

Report Top10 workflow worker:

- `./scripts/dev/run-celery-report-top10-workflow.sh` 启动 `report_top10_workflow` 队列，负责 10 篇研报单篇文案缓存/解析与总编辑 Gem 编排
- `./scripts/dev/stop-celery-report-top10-workflow.sh` 停止 `report_top10_workflow` 队列

Report script material workflow worker:

- `./scripts/dev/run-celery-report-script-material-workflow.sh` 启动 `report_script_material_workflow` 队列，负责 PDF 到可复用单篇口播文案物料
- `./scripts/dev/stop-celery-report-script-material-workflow.sh` 停止 `report_script_material_workflow` 队列

Runtime configuration should come from `.env` or shell environment variables. Do not hardcode service credentials in these scripts.

`publication_tasks` query audit:

- `python3 scripts/dev/analyze-publication-task-queries.py --since "2026-07-10 12:00:00"` 汇总指定时间后的专项日志和旧慢查询日志
- `python3 scripts/dev/analyze-publication-task-queries.py --minutes 60` 检查最近一小时
- 输出按参数化 SQL 指纹聚合的次数、平均/P95/最大耗时、PID 和后端调用位置

Backend startup bootstrap:

- `./scripts/dev/run-backend.sh` 默认启用 `BACKEND_PROCESS_BOOTSTRAP_ENABLED=1`
- 需要完整重启本地环境时优先使用 `./scripts/dev/restart-dev-stack.sh`；它会用独立 session 启动后端，适合从 Codex/终端一键重启。`./scripts/dev/run-backend.sh` 更适合前台调试。
- 默认 `BACKEND_PROCESS_BOOTSTRAP_MODE=ensure`，后端启动后补启动缺失的托管 worker；开发环境按进程角色分配数据库连接：Web 后端 `WEB_DB_POOL_SIZE=4` 保留小连接池，Celery worker 与 scheduler/watchdog 默认 `WORKER_DB_POOL_MODE=null` / `SCHEDULER_DB_POOL_MODE=null`，用完即释放连接，且默认 `*_DB_MAX_OVERFLOW=0`
- 每个 Flask/Celery/scheduler 进程都会独立初始化 SQLAlchemy engine，`DB_POOL_SIZE=1` 仅作为未设置角色变量时的兜底值；连接会设置 `application_name`，便于在 `pg_stat_activity` 中定位占用来源
- 任务准入保护默认启用：数据库压力过高、同类运行任务超过并发预算或同类排队任务超过积压预算时，任务会进入 `deferred_db_pressure` / `deferred_capacity` / `deferred_backlog` 并自动延迟重试，不会继续压数据库
- 手动停止 worker 会写入暂停状态；看门狗和后端启动自举不会自动拉起已暂停的服务。恢复时使用监控页启动按钮或接口 `/api/v1/celery/resume/<service_id>`
- 默认 `LOCAL_PGBOUNCER_ENABLED=1`，`run-backend.sh` 会确保本地 PgBouncer 启动；真实直连库地址保存到 `.env` 的 `DIRECT_DATABASE_URL`，应用侧 `DATABASE_URL` 指向 `127.0.0.1:6432`
- 临时强制重启托管进程：`BACKEND_PROCESS_BOOTSTRAP_MODE=restart ./scripts/dev/run-backend.sh`
- 临时关闭自动恢复：`BACKEND_PROCESS_BOOTSTRAP_ENABLED=0 ./scripts/dev/run-backend.sh`
- 默认托管队列是 `render,platform_upload,cloud_tts,mp3_video_workflow,zsxq_publish,content_pipeline,workflow_notify`；watchdog 守护其中除 `workflow_notify` 以外的 6 个队列。其余队列仍可在监控页手动启动，`all` 可恢复全部已注册队列。默认启动知识星球系统同步、内容历史清理、B站充电人数采集、B站情报每小时同步、YouTube 频道每日同步和最近 3 天视频每日同步计划。可用 `BACKEND_PROCESS_BOOTSTRAP_CELERY_SERVICES`、`CELERY_AUTO_HEAL_SERVICES` 和 `BACKEND_PROCESS_BOOTSTRAP_SCHEDULERS` 指定逗号分隔的服务列表，设为 `none` 可临时禁用 scheduler 自启动

- `./scripts/dev/run-celery-book-commerce.sh` 启动图书带货分析专用队列（并发 1）；仅在完成数据库迁移并启用功能后启动。
