# 东大云课堂字幕导出工具 · macOS 适配版

本项目是基于 [andybi0403/seu-classroom-transcript-exporter](https://github.com/andybi0403/seu-classroom-transcript-exporter) 的非官方 **macOS 适配版**。代码基于原仓库的 [8a4f7d0 版本](https://github.com/andybi0403/seu-classroom-transcript-exporter/tree/8a4f7d0)，沿用了字幕查询、回放音轨处理和按周生成 Word 文档的逻辑。

在 Mac 上双击脚本，用专用 Chrome 窗口登录并打开任意一节课的点播页。工具会尝试识别教学班，批量获取整门课的已有字幕，无需逐节播放。

## macOS 适配内容

- 使用 Finder 可双击的 `.command` 脚本和独立 Chrome 配置，自动识别播放页中的课程请求。
- 专用浏览器和导出请求尝试直连校园网，保留系统代理设置。
- 使用 OpenCC 转换简体中文。除按周生成 Word 和保存 JSON 外，另生成整门课的 Markdown 文稿。
- 检查每节课的字幕量和可用时间戳。结果为空或明显偏短时，继续尝试其他平台字幕接口。
- 在 Apple Silicon 上使用 [MLX Whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper) 和 [large-v3-turbo](https://huggingface.co/mlx-community/whisper-large-v3-turbo) 本地补转写，Metal GPU 批量识别，分段检测中英文。可选 faster-whisper small 作为 CPU 备用。
- 生成《字幕诊断.md》，区分空响应、解析异常、接口错误、字幕过短及本地补转写结果。

## 首次使用

准备好 Google Chrome、[uv](https://docs.astral.sh/uv/) 和 Git。启动脚本会用 uv 创建 Python 3.12 环境并安装依赖，首次运行需联网。

```sh
git clone https://github.com/Je1ghtxyuN/seu-classroom-transcript-exporter-mac.git
cd seu-classroom-transcript-exporter-mac
open .
```

1. 只读平台字幕时，双击 **一键导出.command**。需要补转写时，先联网双击 **准备模型.command**，再双击 **导出并补转写.command**。Apple Silicon 首次准备会下载约 1.61 GB 模型和运行依赖。从旧版升级时也请运行一次准备脚本。
2. 在脚本打开的 Chrome 中登录云课堂，进入目标课程的任意一节点播。保留终端与专用窗口。
3. 等待 Finder 打开 `导出结果` 文件夹。缺少字幕且没有可用音轨的课次无法自动补齐。

双击 **检查已有字幕.command** 可在依赖已安装时离线检查旧导出。它仅更新诊断报告。

仅处理自己有权访问和保存的课程。登录资料、模型和导出内容不随源码分发。更多操作见[使用说明](使用说明.md)。

## 验证范围

模拟测试覆盖 Chrome 请求识别、备用接口、诊断、断点续跑和原字幕保留。音频测试使用 macOS 合成的中英文片段，无需校园账号。真实录音的口音、噪声、短句和句内语言切换会影响识别效果。近期的校内回放地址和权限需在登录后验证。

```sh
.venv/bin/python -m unittest test_recovery
.venv/bin/python test_mac.py
.venv/bin/python test_audio.py mlx
```

## 致谢与许可

感谢原工具作者 Analoop、Word 文档生成器作者 HZL不凉，以及原仓库维护者 andybi0403 和其他贡献者。保留原项目的 [MIT 许可证及版权声明](LICENSE)。
