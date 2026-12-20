#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

if [[ ! -x .venv/bin/python ]]; then
  uv venv --python 3.12 .venv
fi

verify_file() {
  local file=$1 digest=$2
  [[ -f "$file" ]] || return 1
  if [[ ${#digest} == 40 ]]; then
    [[ "$(git hash-object "$file")" == "$digest" ]]
  else
    echo "$digest  $file" | shasum -a 256 -c - >/dev/null 2>&1
  fi
}

download_model_file() {
  local file=$1 digest=$2 server
  if verify_file "$file" "$digest"; then
    echo "已校验 $file"
    return 0
  fi
  for server in "${servers[@]}"; do
    echo "正在下载 $file · ${server%%/models/*}"
    if ! verify_file "$file.part" "$digest"; then
      # A failed connection leaves a resumable partial download.
      curl -fL --connect-timeout 15 --speed-limit 1024 --speed-time 45 --retry 1 \
           -C - "$server/$file" -o "$file.part" || continue
    fi
    if verify_file "$file.part" "$digest"; then
      mv "$file.part" "$file"
      return 0
    fi
    echo "文件校验没有通过，换源重试"
    mv "$file.part" "$file.invalid"
  done
  echo "无法下载 $file，请恢复网络后再次双击准备模型。"
  return 1
}

if [[ "$(uname -m)" == arm64 && "${1:-}" != --cpu ]]; then
  echo "准备 Apple Silicon GPU 模型和运行环境"
  uv pip install --python .venv/bin/python -r requirements-mlx.txt
  .venv/bin/python -c 'import mlx_whisper, mlx.core as mx; assert mx.metal.is_available(), "Metal 不可用"'
  mkdir -p .model/large-v3-turbo
  cd .model/large-v3-turbo
  repo=mlx-community/whisper-large-v3-turbo
  rev=a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb
  servers=("https://modelscope.cn/models/$repo/resolve/master" "https://huggingface.co/$repo/resolve/$rev" "https://hf-mirror.com/$repo/resolve/$rev")
  download_model_file config.json b34fc29e4e11e0a25e812775dd67f4dd16fc2c8eb43d28ae25ff7d660ecb6379
  download_model_file weights.safetensors 951ed3fc1203e6a62467abb2144a96ce7eafca8fa77e3704fdb8635ff3e7f8a6
  echo "MLX Whisper large-v3-turbo 已就绪"
else
  uv pip install --python .venv/bin/python -r requirements.txt
  mkdir -p .model
  cd .model
  repo=Systran/faster-whisper-small
  rev=536b0662742c02347bc0e980a01041f333bce120
  servers=("https://hf-mirror.com/$repo/resolve/$rev" "https://huggingface.co/$repo/resolve/$rev")
  download_model_file config.json e5047537059bd8f182d9ca64c470201585015187
  download_model_file tokenizer.json 7818adb6de9fa3064d3ff81226fdd675be1f6344
  download_model_file vocabulary.txt c9074644d9d1205686f16d411564729461324b75
  download_model_file model.bin 3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671
  echo "faster-whisper small 已就绪"
fi
