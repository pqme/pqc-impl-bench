#!/bin/sh
# Builds a portable /agent-server (standalone Python + OpenHands) that runs on glibc >= 2.28.
set -eu
version="$1"
python_version="$2"
pip install --quiet --no-cache-dir "uv==0.9.5"
export UV_PYTHON_INSTALL_DIR=/agent-server/python UV_NO_CACHE=1
uv python install "$python_version"
uv venv --python-preference only-managed --python "$python_version" /agent-server/.venv
uv pip install --python /agent-server/.venv/bin/python --python-platform x86_64-manylinux_2_28 \
    "openhands-agent-server==$version" "openhands-tools==$version" "openhands-sdk==$version"
uv pip freeze --python /agent-server/.venv/bin/python > /agent-server/requirements.lock
/agent-server/.venv/bin/python -c "import openhands.agent_server, openhands.tools.terminal"
