# RecallFrame · 忆帧

[简体中文](README.zh-CN.md) · [32-second demo](samples/public/demo/recallframe.mp4) · [Run from source](#developer-source-trial) · [Feedback](CONTRIBUTING.md)

**Can you explain what you just watched?** Click **记录想法** to pause a lesson, capture the frame and record your explanation. Come back to that exact moment and hear what you thought the first time.

**Windows 10/11 x64 · Alpha 0.1.0a1 · Source only · MIT**

The interface is in Chinese. No account or API key is required. Voice recording works without a transcription engine. Local transcription requires separate setup.

![A spoken reflection beside the lesson at 00:42](samples/public/demo/review.png)

[Watch](samples/public/demo/watch.png) → [Record](samples/public/demo/record.png) → [Annotate a screenshot](samples/public/demo/note.png)

Actual UI with a synthetic lesson and simulated transcription. Course ZIPs contain recordings and screenshots. Keep them private.

### Try it in a minute

After setup, import `samples/public/demo/recallframe.mp4` with **导入视频**. Start playback, click **记录想法**, then **停止录音** after a sentence. Open **想法和截图** to replay your thought and revisit the frame.

What slowed you down? Would you listen again tomorrow? Tell us in Issues.

## Product principles

- Local-first; no cloud service or API key is required for the core workflow.
- Original recordings and raw transcripts are immutable evidence, not drafts for AI to overwrite.
- Course evidence, learner reflection, provisional understanding, and manually
  imported AI analysis remain separate.
- Windows 10/11 x64 is the first target. macOS and Linux are roadmap items, not current claims.
- Public examples must be synthetic or clearly licensed for redistribution.

## Included in the source-preview candidate

- Import and play local videos, including multi-selection batch import.
- Remember playback position and use common playback speeds.
- Click Record Thought to pause, capture the frame/time, and start recording;
  stopping saves automatically and queues local transcription when available.
- Transcribe locally through a replaceable `whisper.cpp` adapter when the
  developer has separately installed the approved runtime and model.
- Review saved thoughts, append corrections, supplements, and understanding
  snapshots, and jump back to the video moment.
- Export all saved thoughts for the current course as a ZIP from saved history:
  offline HTML, layered JSON, original WAV/PNG assets, and a SHA-256 manifest.
  Extract the ZIP before opening the HTML. Missing assets and pending
  transcription are reported; lesson videos and unsaved drafts are excluded.
- Prepare a hash-manifested AI analysis folder without an API, then optionally
  import the resulting Markdown as a separate append-only note.

Archive restore, full data removal and uninstall flows,
portable packaging, and legacy migration remain roadmap work. See `ROADMAP.md`.

## Review with your preferred AI agent

Click **AI 分析** on a thought card, save your understanding, then choose **准备 AI 分析材料**. Review the text and optional screenshot before sharing. Ask a file-capable agent to follow `分析任务.md` and write `输出/分析结果.md`. For a read-only agent, save its Markdown response there as UTF-8 yourself. Click **导入 AI 分析结果** on the same thought to append the result. RecallFrame makes no model request. Your chosen agent may use cloud services.

## Installation

No installable build exists yet. The planned release will provide:

- an agent-assisted installation guide;
- a Windows x64 portable ZIP;
- a Windows x64 installer;
- checksums and a machine-readable release manifest.

Agents must follow `docs/agent-installation.md` and use a verified release artifact instead of improvising a source build.

### Developer source trial

The repository contains the tested PySide6 source trial, not a packaged player.
It currently requires Python 3.12 and pins the tested PySide6 6.11.2 dependency:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[playback]"
.\.venv\Scripts\recallframe-trial.exe
```

The trial stores local development data under `.local-data/manual-trial/`.
Neither the source repository nor this command installs `whisper.cpp` or a
Whisper model. See `docs/pyside6-dependency-review.md`,
`docs/whisper-cpp-engine-review.md`, and `THIRD_PARTY_NOTICES.md`.

## Privacy

Development data belongs in `.local-data/`, which is ignored by Git. Never place personal videos, audio, transcripts, screenshots, databases, tokens, or absolute local paths in tracked files. See `PRIVACY.md` and `docs/privacy-model.md`.

## Documentation

- Chinese overview: `README.zh-CN.md`
- Development plan: `docs/development-plan.md`
- Architecture: `docs/architecture.md`
- Data format: `docs/data-format.md`
- AI analysis-folder design: `docs/ai-comparison-design.md`
- Local transcription engine review: `docs/whisper-cpp-engine-review.md`
- Agent installation contract: `docs/agent-installation.md`
- Release checklist: `docs/release-checklist.md`
- Source-preview audit: `docs/source-preview-audit.md`
- Third-party notices: `THIRD_PARTY_NOTICES.md`
- Changelog: `CHANGELOG.md`

## License

RecallFrame is licensed under the MIT License. Third-party components retain
their own licenses. See `LICENSE` and `THIRD_PARTY_NOTICES.md`.
