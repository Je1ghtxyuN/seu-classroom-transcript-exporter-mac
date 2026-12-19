#!/bin/zsh
set -eu
cd "${0:A:h}"
mkdir -p .model
cd .model
download_model_file() {
  local file=$1 digest=$2 server
  if [[ -f "$file" ]]; then
    if [[ "$file" == model.bin ]]; then
      if echo "$digest  $file" | shasum -a 256 -c -; then return 0; fi
    elif [[ "$(git hash-object "$file")" == "$digest" ]]; then return 0; fi
  fi
  for server in hf-mirror.com huggingface.co; do
    if curl -fL --connect-timeout 12 --speed-limit 100 --speed-time 35 --retry 1 "https://$server/Systran/faster-whisper-small/resolve/536b0662742c02347bc0e980a01041f333bce120/$file" -o "$file.download"; then
      if [[ "$file" == model.bin ]]; then
        echo "$digest  $file.download" | shasum -a 256 -c - || continue
      else
        [[ "$(git hash-object "$file.download")" == "$digest" ]] || continue
      fi
      mv "$file.download" "$file"
      return 0
    fi
  done
  echo "模型下载失败，请检查网络后重新运行"
  return 1
}
download_model_file config.json e5047537059bd8f182d9ca64c470201585015187
download_model_file tokenizer.json 7818adb6de9fa3064d3ff81226fdd675be1f6344
download_model_file vocabulary.txt c9074644d9d1205686f16d411564729461324b75
download_model_file model.bin 3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671
echo "模型就绪"
