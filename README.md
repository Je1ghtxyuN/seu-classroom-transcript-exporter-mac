# 东大云课堂字幕导出工具 · macOS 适配版

本项目是基于 [andybi0403/seu-classroom-transcript-exporter](https://github.com/andybi0403/seu-classroom-transcript-exporter) 的非官方 **macOS 适配版**。代码基于原仓库的 [8a4f7d0 版本](https://github.com/andybi0403/seu-classroom-transcript-exporter/tree/8a4f7d0)，沿用了字幕查询、回放音轨处理和按周生成 Word 文档的逻辑。

在 Mac 上双击脚本，用专用 Chrome 窗口登录并打开任意一节课的点播页。工具会尝试识别教学班，批量获取整门课的已有字幕，无需逐节播放。

## macOS 适配内容

- 使用 Finder 可双击的 `.command` 脚本和独立 Chrome 配置，自动识别播放页中的课程请求。
- 专用浏览器和导出请求尝试直连校园网，保留系统代理设置。
- 使用 OpenCC 转换简体中文。除按周生成 Word 和保存 JSON 外，另生成整门课的 Markdown 文稿。
- 可选用 faster-whisper 在本机补转写没有平台字幕的回放。当前仅提供本地识别。

## 首次使用

准备好 Google Chrome、[uv](https://docs.astral.sh/uv/) 和 Git。启动脚本会用 uv 创建 Python 3.12 环境并安装依赖，首次运行需联网。

```sh
git clone https://github.com/Je1ghtxyuN/seu-classroom-transcript-exporter-mac.git
cd seu-classroom-transcript-exporter-mac
open .
```

1. 双击 **一键导出.command** 获取已有字幕。若还需要补转写，先联网双击 **准备模型.command**，下载并校验约 484 MB 的 Whisper small 模型，再双击 **导出并补转写.command**。
2. 在脚本打开的 Chrome 中登录云课堂，进入目标课程的任意一节点播。保留终端与专用窗口。
3. 等待 Finder 打开 `导出结果` 文件夹。缺少字幕且没有可用音轨的课次无法自动补齐。

仅处理自己有权访问和保存的课程。登录资料、模型和导出内容不随源码分发。更多操作见[使用说明](使用说明.md)。

## 验证范围

在 Apple Silicon Mac 上使用模拟课程测试了 Chrome 请求识别、字幕导出及续跑，并用合成中文语音测试了离线转写。尚未验证真实云课堂登录和点播接口。

## 致谢与许可

感谢原工具作者 Analoop、Word 文档生成器作者 HZL不凉，以及原仓库维护者 andybi0403 和其他贡献者。保留原项目的 [MIT 许可证及版权声明](LICENSE)。
