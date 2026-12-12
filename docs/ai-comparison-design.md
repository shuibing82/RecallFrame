# AI analysis folder — data and interaction design

## Decision

RecallFrame does not call an AI API, select a provider, run a model, or manage
model jobs. It prepares a filtered folder that the learner can explicitly ask an
AI agent with folder access to read. The learner then saves a Markdown
result in that folder and may explicitly import it back into RecallFrame.

Schema v4 remains sufficient. A successful manual import appends one completed
row to the existing `ai_annotations` table because that table already separates
external analysis from course evidence, original learner input, human
corrections, and provisional-understanding snapshots. The historical table and
`recallframe.ai-evidence-refs.v1` name remain an internal compatibility detail;
they do not imply an API connection. No schema v5, migration, database backup,
or job lifecycle is needed.

## User flow

Click `AI 分析` on a thought card. The dialog opens the understanding editor if more evidence is needed, or the analysis panel when ready.

1. RecallFrame previews the selected learner-text source, supplement count,
   understanding-card history count, course grounding, and whether one saved
   course frame is available.
2. The learner may include or exclude that one frame, then presses `准备 AI 分析材料` and chooses a destination folder.
3. RecallFrame creates a new, non-overwriting package below that exact folder.
   A destination inside any Git worktree or the private RecallFrame data root is
   rejected.
4. The learner asks an AI agent with folder access to read the package
   and save `输出/分析结果.md`.
5. `导入 AI 分析结果` asks the learner to select that file. RecallFrame
   verifies the package manifest, every declared input hash, reflection/evidence
   membership, grounding state, and required result sections before appending a
   final result.

There is no automatic run, watcher, upload, retry job, provider selection, token
or cost tracking, and no adapter availability state in the UI.

## Package contract

```text
RecallFrame-AI分析-<timestamp>-<record>/
  分析任务.md
  课程证据.md
  学习者输入.md
  理解卡片历史.md
  manifest.json
  课程帧/
    课程帧.png              # only when explicitly included and available
  输出/
    结果说明.md
    分析结果.md          # created by the learner's AI agent
```

`manifest.json` uses `recallframe.agent-analysis-package.v1`. It contains only
relative package paths, SHA-256, byte lengths, the record ID, grounding state,
the existing versioned evidence-reference envelope, privacy declarations, and
the result contract. It does not contain copied learner text, absolute paths,
account data, or secrets.

The package includes:

- the selected main learner input: latest human transcript revision, otherwise
  latest machine transcript, legacy transcript, or immutable primary text;
- typed supplements kept separate from spoken or primary text;
- every three-part understanding-card snapshot in append order;
- teacher text only when it exists;
- one captured course frame only when selected.

It excludes original audio, the full lesson video, video/local asset paths,
unselected records, account information, API keys, and model/runtime files.

## Grounding rule

Teacher text makes `course_grounding: grounded`; its absence makes
`course_grounding: DATA_GAP`. A selected frame remains narrow visual evidence
and does not by itself establish the teacher's complete claim. With
`DATA_GAP`, AI may inspect internal consistency, specificity, missing links,
and questions to verify, but must not label the learner correct or incorrect
against the course.

## Result contract

`分析结果.md` must use these first-level headings:

1. `一句话结论`
2. `带来源的证据对照`
3. `可能的误解、遗漏条件和反例`
4. `应用成立条件及最小验证`
5. `开放问题（按优先级）`
6. `下一轮学习动作`
7. `来源与推断边界`

Evidence comparisons use `[支持]`, `[部分支持]`, `[未找到依据]`, or
`[DATA_GAP]`. The final section explicitly distinguishes `课程证据`,
`用户理解`, and `AI 推断`. The task requests one to three next learning
actions and preserves unresolved data gaps.

Imported rows are attributed to `manual-folder-workflow / unrecorded`. This is
deliberately honest: RecallFrame knows that the file was manually imported but
does not know which model the learner used. Import never updates an existing
result or any learner-owned layer.

## Rollback and later gates

This slice changes no schema and writes no package until the learner chooses a
destination. Git rollback is sufficient for the application change; previously
created packages are ordinary user-owned folders, and previously imported
schema-v4 rows remain readable by the prior foundation.

Model/provider automation, background attempts, cancellation/retry, costs,
prompt-payload retention, or resumable jobs are outside this direction. Any
future proposal for them requires a separate privacy review and, if persistent
job state is required, a schema-v5 migration/backup/rollback design before
implementation.
