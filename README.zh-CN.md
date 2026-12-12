# 忆帧 RecallFrame

[English](README.md) · [32 秒演示](samples/public/demo/recallframe.mp4) · [源码试运行](#开发者源码试运行) · [反馈指南](CONTRIBUTING.md)

**看视频时，把自己的思考留下来。** 看懂了一个概念，试试不看字幕，自己讲一遍。点击「记录想法」，忆帧会暂停视频、截下这一帧并开始录音。以后点回这个时间点，就能对照原画面，听听自己当时怎么想。

**Windows 10/11 x64 · Alpha 0.1.0a1 · 仅提供源码 · MIT**

界面为中文。无需账号或 API Key。转写需另配本地组件，未配置时仍可保存录音。

![第 42 秒的画面和自己的口述复盘](samples/public/demo/review.png)

[观看](samples/public/demo/watch.png) → [暂停口述](samples/public/demo/record.png) → [给截图写下疑问](samples/public/demo/note.png)

演示使用真实界面、合成课件和模拟转写。完整课程 ZIP 含录音和截图，请勿上传到公开讨论区。

### 用一分钟试试

启动后导入仓库里的 `samples/public/demo/recallframe.mp4`，播放到任意位置，点击「记录想法」，说一句自己的理解，再点「停止录音」。打开「想法和截图」，试听并跳回原处。不方便说话时，可以选择文字记录。

**欢迎直接说哪里不好用。** 你在哪一步停住了？隔天还会回来听吗？欢迎在 Issues 留下具体经历，一两句话就好。

## 核心原则

- 核心流程本地优先，不强制云服务或 API Key。
- 原始录音和 Whisper 原始转录属于证据，不允许被 AI 润色稿覆盖。
- 课程证据、我的原始口述、我的暂定理解、手动导回的 GPT 分析结果必须分层保存。
- 首发目标仅为 Windows 10/11 x64；macOS 和 Linux 尚未承诺支持。
- 公开示例只能使用合成内容或权利明确的公开素材。

## 源码预览候选已包含

- 导入并播放本地视频；导入窗口支持 Ctrl/Shift 多选，批量检查后加入播放列表；
- 播放列表支持“移除选中视频”和“清空播放列表”（清空前确认）；保留原文件、想法和进度，重新导入同一路径下未改变的原视频可恢复；
- 录音停止后，转写文字直接更新到同一侧栏的想法卡片；记录按保存顺序向下排列，可原地试听、展开补充或修正，并导出本课想法；
- 保存播放位置并提供常用倍速；
- 点击“记录想法”即暂停、锁定时间点、截图并开始录音；点击“停止录音”
  后自动保存，并在本地转写组件可用时自动转写；
- 在开发者另行安装已核对的运行程序和模型后，通过可替换的本地
  `whisper.cpp` 适配器转录；
- 查看已保存想法，追加人工修正、后续补充和理解卡片，并跳回对应视频时间点；
- 在“已保存想法”中点击“导出本课想法 ZIP”，打包本课所有已保存的文字、
  原始录音、截图、时间点、修正和批注；解压后打开“想法记录.html”即可阅读和播放；
- 无 API 地生成带哈希清单的 GPT 分析文件夹，并可把结果 Markdown
  作为独立的追加式批注手动导回；

导出包恢复、完整数据清理与卸载流程、便携版、安装包和
旧版迁移仍属于后续路线图，不能当作当前能力。详见 `ROADMAP.md`。

导出另含“记录数据.json”和 SHA-256 校验清单，不包含课程视频或未保存草稿。
转写未完成或素材缺失会在导出结果中提示。停止录音后的保存若失败，会保留
录音并显示“重试保存”；没有安装转写组件时，原始录音仍会保存。

## 未来安装方式

当前尚无可安装版本。正式发布时计划同时提供：

- 智能体辅助安装说明；
- Windows x64 便携版 ZIP；
- Windows x64 安装包；
- SHA-256 校验文件和机器可读发布清单。

智能体安装必须遵守 `docs/agent-installation.md`，使用经过验证的 Release 成品，不得自行猜测并直接构建源码。

### 开发者源码试运行

源码候选当前要求 Python 3.12，并固定使用已测试的 PySide6 6.11.2：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[playback]"
.\.venv\Scripts\recallframe-trial.exe
```

试运行数据保存在 `.local-data/manual-trial/`。上述命令和源码仓库都不会
安装 `whisper.cpp` 或 Whisper 模型。第三方边界见
`THIRD_PARTY_NOTICES.md`。

## 隐私

开发期数据只能放入已被 Git 忽略的 `.local-data/`。不得把私人视频、录音、转录、截图、数据库、Token 或本机绝对路径加入 Git。详细规则见 `PRIVACY.md` 和 `docs/privacy-model.md`。

## 许可证

RecallFrame 自有代码和文档采用 MIT License。第三方组件仍遵循各自许可证，
详见 `LICENSE` 和 `THIRD_PARTY_NOTICES.md`。
