#!/bin/bash

# YouTube Analytics 后端启动脚本
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$PROJECT_ROOT"

echo "🚀 正在启动后端服务器 (Flask)..."

# 检查虚拟环境
if [ -d "venv" ]; then
    source venv/bin/activate
else
    echo "❌ 未找到虚拟环境 venv，请先创建并安装依赖。"
    exit 1
fi

# 设置环境变量
export FLASK_ENV=development
export FLASK_DEBUG=1
export FLASK_USE_RELOADER=${FLASK_USE_RELOADER:-0}
export PYTHONUNBUFFERED=1
export DATABASE_TYPE=${DATABASE_TYPE:-postgresql}
export DB_PROCESS_ROLE=${DB_PROCESS_ROLE:-web}
export WEB_DB_POOL_MODE=${WEB_DB_POOL_MODE:-queue}
export WEB_DB_POOL_SIZE=${WEB_DB_POOL_SIZE:-4}
export WEB_DB_MAX_OVERFLOW=${WEB_DB_MAX_OVERFLOW:-0}
export WORKER_DB_POOL_MODE=${WORKER_DB_POOL_MODE:-null}
export WORKER_DB_POOL_SIZE=${WORKER_DB_POOL_SIZE:-1}
export WORKER_DB_MAX_OVERFLOW=${WORKER_DB_MAX_OVERFLOW:-0}
export SCHEDULER_DB_POOL_MODE=${SCHEDULER_DB_POOL_MODE:-null}
export SCHEDULER_DB_POOL_SIZE=${SCHEDULER_DB_POOL_SIZE:-1}
export SCHEDULER_DB_MAX_OVERFLOW=${SCHEDULER_DB_MAX_OVERFLOW:-0}
export DB_POOL_MODE=${DB_POOL_MODE:-queue}
export DB_POOL_SIZE=${DB_POOL_SIZE:-1}
export DB_MAX_OVERFLOW=${DB_MAX_OVERFLOW:-0}
export DB_CONNECT_TIMEOUT=${DB_CONNECT_TIMEOUT:-5}
export TASK_ADMISSION_GUARD_ENABLED=${TASK_ADMISSION_GUARD_ENABLED:-1}
export TASK_ADMISSION_DB_MIN_FREE_CONNECTIONS=${TASK_ADMISSION_DB_MIN_FREE_CONNECTIONS:-10}
export TASK_ADMISSION_DB_MAX_USED_RATIO=${TASK_ADMISSION_DB_MAX_USED_RATIO:-0.85}
export TASK_ADMISSION_DB_MAX_IDLE_IN_TX=${TASK_ADMISSION_DB_MAX_IDLE_IN_TX:-5}
export TASK_ADMISSION_RETRY_DELAY_SECONDS=${TASK_ADMISSION_RETRY_DELAY_SECONDS:-180}
export TASK_ADMISSION_FEATURE_BACKLOG_LIMITS=${TASK_ADMISSION_FEATURE_BACKLOG_LIMITS:-publisher=12,report_audio_workflow=10,report_pdf_audio_workflow=10,report_script_material_workflow=50,report_top10_workflow=5,mp3_video_workflow=5,content_pdf_clean=10,content_audio_clean=5,zsxq_clean_output_publish=5}
export ZSXQ_SYNC_DB_RETRIES=${ZSXQ_SYNC_DB_RETRIES:-5}
export ZSXQ_SYNC_DB_RETRY_DELAY_SECONDS=${ZSXQ_SYNC_DB_RETRY_DELAY_SECONDS:-60}
export LOCAL_PGBOUNCER_ENABLED=${LOCAL_PGBOUNCER_ENABLED:-1}
export BACKEND_PROCESS_BOOTSTRAP_ENABLED=${BACKEND_PROCESS_BOOTSTRAP_ENABLED:-1}
export BACKEND_PROCESS_BOOTSTRAP_MODE=${BACKEND_PROCESS_BOOTSTRAP_MODE:-ensure}
export BACKEND_PROCESS_BOOTSTRAP_CELERY_SERVICES=${BACKEND_PROCESS_BOOTSTRAP_CELERY_SERVICES:-default}
export BACKEND_PROCESS_BOOTSTRAP_SCHEDULERS=${BACKEND_PROCESS_BOOTSTRAP_SCHEDULERS:-zsxq_auto,content_retention,bilibili_charging,bilibili_intelligence_sync,youtube_channel_sync,youtube_video_sync}
export BACKEND_PROCESS_BOOTSTRAP_WATCHDOG=${BACKEND_PROCESS_BOOTSTRAP_WATCHDOG:-1}
export CELERY_AUTO_HEAL_SERVICES=${CELERY_AUTO_HEAL_SERVICES:-$BACKEND_PROCESS_BOOTSTRAP_CELERY_SERVICES}
export CELERY_AUTO_HEAL_REQUEUE_STALE_TASKS=${CELERY_AUTO_HEAL_REQUEUE_STALE_TASKS:-1}

"$PROJECT_ROOT/venv/bin/python" "$SCRIPT_DIR/check-runtime-redis.py"

if [[ "$LOCAL_PGBOUNCER_ENABLED" =~ ^(1|true|yes|on)$ ]]; then
  "$SCRIPT_DIR/run-local-pgbouncer.sh"
fi

"$PROJECT_ROOT/venv/bin/python" "$SCRIPT_DIR/check-runtime-schema.py"

cd "$PROJECT_ROOT/src/backend"
# Replace this launcher with Flask so runtime/backend.pid identifies the
# process that actually owns the listening socket.
exec python app.py
