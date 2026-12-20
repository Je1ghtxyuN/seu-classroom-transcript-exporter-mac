#!/bin/zsh
set -eu
cd "${0:A:h}"
./一键导出.command --diagnose
open ./导出结果
