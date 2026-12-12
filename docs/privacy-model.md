# Privacy model

## Threats considered

- accidental Git tracking of private media or local databases;
- absolute paths, usernames, tokens, or personal notes in examples and logs;
- an export unintentionally revealing local filesystem details;
- a GPT analysis folder exposing more local evidence than the learner selected;
- a modified analysis package rebinding a result to the wrong record;
- an installer or agent reading unrelated user files;
- a future AI feature sending evidence without informed consent;
- untrusted import packages using path traversal or oversized files;
- third-party binaries or models without verified provenance.

## Controls

- deny-by-default `.gitignore` rules for media, databases, models, logs, and local data;
- synthetic fixtures only in `samples/public/`;
- automated tracked-file, history, secret, path, and license audits before release;
- relative paths and SHA-256 manifests in exported packages;
- no mandatory account, cloud service, API key, or local network listener;
- least-privilege installation without administrator rights by default;
- explicit consent and payload preview before any future external AI call;
- strict archive validation and bounded resource use during import;
- GPT analysis packages are created only after the learner selects a destination;
  Git worktrees and the private data root are rejected, each input uses a
  relative path plus SHA-256, and every input is rechecked before manual result
  import;
- GPT analysis packages contain selected text layers and, only when enabled,
  one captured course frame. They exclude original audio, full lesson video,
  absolute paths, accounts, secrets, models, and runtime files;
- RecallFrame never calls or monitors GPT. Import begins only when the learner
  selects `输出/GPT分析结果.md`, records the model as unrecorded, and appends a
  separate result without replacing evidence, revisions, or understanding cards;
- missing teacher text remains `DATA_GAP`; a course frame cannot silently
  upgrade that state to lesson-grounded correctness;
- microphone enumeration remains local, and capture starts only after the user
  presses the dedicated record button;
- unsaved WAV drafts stay under the private temporary directory and are removed
  on cancel, recorder failure, mode switch, or window close;
- saved original WAV files remain local evidence; capture performs no automatic
  upload, external AI processing, or microphone gain. After a voice record
  commits successfully, the configured local transcription component starts
  automatically against that saved WAV. Text-only saves and unavailable local
  components start no task. The task is cancellable and cannot delay, roll back,
  replace, or modify the original WAV or its frame;
- video-frame evidence is copied only from the existing local Qt decode output;
  it never captures the desktop, application window, or unrelated screen area;
- the locked PNG stays in memory until save, and only a successful transactional
  commit writes it under the private `assets/frames` directory. Cancel, failure,
  and window close leave no frame file or metadata;
- background transcription reads only the already-saved original WAV selected
  through application services, verifies its recorded size and SHA-256, and
  never sends it to a network service;
- adapter work runs off the Qt thread. The selected `whisper.cpp` adapter runs in
  a separate local process so cancellation and window close can terminate it
  without freezing Qt. Failure, cancellation, and retry do not modify the WAV,
  frame, typed input, or reflection record;
- adapter configuration stored with an attempt must contain only non-secret,
  non-path attribution needed for reproducibility. Raw tracebacks, credentials,
  and unrelated local paths are not transcription metadata;
- schema v4 itself downloads and bundles nothing. The separately approved local
  development installation records official release hashes, stays below
  Git-ignored `.local-data/`, performs no automatic update, and never stores its
  absolute paths as attempt metadata;
- the 48 kHz original WAV is never converted in place. `whisper.cpp` receives a
  temporary 16 kHz PCM derivative that is removed after success, failure, or
  cancellation;
- model/runtime redistribution, deletion UX, signing, and natural-speech quality
  remain separate release and acceptance gates.

## Data deletion

The MVP must provide documented deletion for a reflection, course record, trash, downloaded transcription model, and the entire RecallFrame data directory. Deleting RecallFrame must never delete the original lesson video.
