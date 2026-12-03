#!/bin/sh
set -eu
runner_root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if [ -x "$runner_root/../.venv/bin/python" ]; then
    exec "$runner_root/../.venv/bin/python" -B "$runner_root/loopback_fixture_runner.py" "$@"
elif command -v uv >/dev/null 2>&1; then
    exec uv run python -B "$runner_root/loopback_fixture_runner.py" "$@"
else
    exec python3 -B "$runner_root/loopback_fixture_runner.py" "$@"
fi
