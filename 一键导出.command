#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
if [[ ! -x .venv/bin/python ]]; then
  uv venv --python 3.12 .venv
fi
if ! .venv/bin/python -c "import playwright, opencc" 2>/dev/null; then
  uv pip install --python .venv/bin/python -r requirements.txt
fi
unset http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY
export HF_HUB_OFFLINE=1
exec .venv/bin/python -u export.py "$@"
