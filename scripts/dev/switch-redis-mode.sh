#!/bin/bash

# Switch Redis between machine-local (127.0.0.1:6379) and remote cloud Redis
# while keeping PostgreSQL (DATABASE_URL / DIRECT_DATABASE_URL) untouched.
#
# Examples:
#   ./scripts/dev/switch-redis-mode.sh status
#   ./scripts/dev/switch-redis-mode.sh local --restart
#   ./scripts/dev/switch-redis-mode.sh cloud --restart
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

if [ -x "$PROJECT_ROOT/venv/bin/python" ]; then
  PYTHON_BIN="$PROJECT_ROOT/venv/bin/python"
elif [ -x "$PROJECT_ROOT/venv-3.11/bin/python" ]; then
  PYTHON_BIN="$PROJECT_ROOT/venv-3.11/bin/python"
else
  PYTHON_BIN="$(command -v python3)"
fi

exec "$PYTHON_BIN" "$SCRIPT_DIR/switch_redis_mode.py" "$@"
