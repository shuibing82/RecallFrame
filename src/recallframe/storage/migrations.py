"""Forward-only SQLite migrations."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    name: str
    sql: str


MIGRATIONS = (
    Migration(
        version=1,
        name="initial_storage_foundation",
        sql=r"""
CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    applied_at TEXT NOT NULL
);

CREATE TABLE courses (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE TABLE video_sources (
    id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES courses(id),
    local_path TEXT NOT NULL,
    file_size INTEGER CHECK (file_size IS NULL OR file_size >= 0),
    mtime_ns INTEGER CHECK (mtime_ns IS NULL OR mtime_ns >= 0),
    fingerprint_sha256 TEXT CHECK (
        fingerprint_sha256 IS NULL OR length(fingerprint_sha256) = 64
    ),
    availability TEXT NOT NULL DEFAULT 'unknown'
        CHECK (availability IN ('unknown', 'present', 'missing')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_video_sources_course ON video_sources(course_id);

CREATE TABLE video_relink_events (
    id TEXT PRIMARY KEY,
    video_source_id TEXT NOT NULL REFERENCES video_sources(id),
    previous_path TEXT NOT NULL,
    replacement_path TEXT NOT NULL,
    expected_fingerprint_sha256 TEXT,
    observed_fingerprint_sha256 TEXT,
    confirmed_at TEXT NOT NULL,
    CHECK (
        expected_fingerprint_sha256 IS NULL
        OR length(expected_fingerprint_sha256) = 64
    ),
    CHECK (
        observed_fingerprint_sha256 IS NULL
        OR length(observed_fingerprint_sha256) = 64
    )
);

CREATE TABLE reflections (
    id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES courses(id),
    position_ms INTEGER NOT NULL CHECK (position_ms >= 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE INDEX idx_reflections_course_position
    ON reflections(course_id, position_ms);

CREATE TABLE assets (
    id TEXT PRIMARY KEY,
    relative_path TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('audio', 'frame', 'screenshot')),
    media_type TEXT NOT NULL,
    byte_length INTEGER NOT NULL CHECK (byte_length >= 0),
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    created_at TEXT NOT NULL,
    deleted_at TEXT
);

-- Layer 1: material that points back to the course itself.
CREATE TABLE course_evidence (
    id TEXT PRIMARY KEY,
    reflection_id TEXT NOT NULL REFERENCES reflections(id),
    captured_at_ms INTEGER NOT NULL CHECK (captured_at_ms >= 0),
    frame_asset_id TEXT REFERENCES assets(id),
    teacher_transcript TEXT,
    source_locator_json TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_course_evidence_reflection ON course_evidence(reflection_id);

-- Layer 2: immutable original learner audio and raw machine transcript.
CREATE TABLE original_reflections (
    id TEXT PRIMARY KEY,
    reflection_id TEXT NOT NULL REFERENCES reflections(id),
    audio_asset_id TEXT NOT NULL REFERENCES assets(id),
    raw_transcript TEXT,
    transcript_engine TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_original_reflections_reflection
    ON original_reflections(reflection_id);

CREATE TRIGGER original_reflections_no_update
BEFORE UPDATE ON original_reflections
BEGIN
    SELECT RAISE(ABORT, 'original reflections are immutable');
END;

CREATE TRIGGER original_reflections_no_delete
BEFORE DELETE ON original_reflections
BEGIN
    SELECT RAISE(ABORT, 'original reflections are immutable');
END;

CREATE TRIGGER original_audio_assets_protect_content
BEFORE UPDATE ON assets
WHEN OLD.id IN (SELECT audio_asset_id FROM original_reflections)
AND (
    NEW.relative_path IS NOT OLD.relative_path
    OR NEW.kind IS NOT OLD.kind
    OR NEW.media_type IS NOT OLD.media_type
    OR NEW.byte_length IS NOT OLD.byte_length
    OR NEW.sha256 IS NOT OLD.sha256
    OR NEW.created_at IS NOT OLD.created_at
)
BEGIN
    SELECT RAISE(ABORT, 'original audio content metadata is immutable');
END;

CREATE TRIGGER original_audio_assets_no_delete
BEFORE DELETE ON assets
WHEN OLD.id IN (SELECT audio_asset_id FROM original_reflections)
BEGIN
    SELECT RAISE(ABORT, 'original audio assets are immutable');
END;

-- A correction never modifies the raw transcript above.
CREATE TABLE learner_revisions (
    id TEXT PRIMARY KEY,
    original_reflection_id TEXT NOT NULL REFERENCES original_reflections(id),
    corrected_transcript TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Layer 3: explicitly provisional learner interpretation.
CREATE TABLE provisional_understandings (
    id TEXT PRIMARY KEY,
    reflection_id TEXT NOT NULL REFERENCES reflections(id),
    explanation TEXT,
    application_idea TEXT,
    question TEXT,
    follow_up_note TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_provisional_reflection
    ON provisional_understandings(reflection_id);

-- Layer 4: optional AI comparison, append-only and separately attributed.
CREATE TABLE ai_annotations (
    id TEXT PRIMARY KEY,
    reflection_id TEXT NOT NULL REFERENCES reflections(id),
    body TEXT NOT NULL,
    evidence_refs_json TEXT NOT NULL DEFAULT '[]',
    provider TEXT,
    model TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_ai_annotations_reflection ON ai_annotations(reflection_id);

CREATE TABLE trash_entries (
    id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    original_relative_path TEXT,
    trash_relative_path TEXT,
    snapshot_json TEXT NOT NULL,
    trashed_at TEXT NOT NULL,
    restored_at TEXT,
    purged_at TEXT
);
CREATE INDEX idx_trash_active ON trash_entries(restored_at, purged_at);

-- Generic provenance makes future import adapters idempotent without coupling
-- this schema to an unknown legacy format.
CREATE TABLE import_batches (
    id TEXT PRIMARY KEY,
    source_kind TEXT NOT NULL,
    source_schema_version TEXT,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('started', 'complete', 'failed')),
    summary_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE import_mappings (
    batch_id TEXT NOT NULL REFERENCES import_batches(id),
    source_entity_type TEXT NOT NULL,
    source_entity_id TEXT NOT NULL,
    target_entity_type TEXT NOT NULL,
    target_entity_id TEXT NOT NULL,
    PRIMARY KEY (batch_id, source_entity_type, source_entity_id)
);
""",
    ),
    Migration(
        version=2,
        name="playback_position_recovery",
        sql=r"""
CREATE TABLE playback_positions (
    video_source_id TEXT PRIMARY KEY REFERENCES video_sources(id),
    position_ms INTEGER NOT NULL CHECK (position_ms >= 0),
    updated_at TEXT NOT NULL
);
""",
    ),
    Migration(
        version=3,
        name="multimodal_original_input",
        sql=r"""
-- Text captured during the original reflection session. Voice remains in the
-- existing original_reflections table so its evidence contract is unchanged.
CREATE TABLE original_text_entries (
    id TEXT PRIMARY KEY,
    reflection_id TEXT NOT NULL REFERENCES reflections(id),
    role TEXT NOT NULL CHECK (role IN ('primary', 'supplement')),
    sequence_index INTEGER NOT NULL CHECK (sequence_index >= 0),
    body TEXT NOT NULL CHECK (length(trim(body)) > 0),
    created_at TEXT NOT NULL,
    UNIQUE (reflection_id, sequence_index)
);
CREATE UNIQUE INDEX idx_original_text_one_primary
    ON original_text_entries(reflection_id) WHERE role = 'primary';
CREATE INDEX idx_original_text_reflection
    ON original_text_entries(reflection_id, sequence_index);

CREATE TRIGGER original_text_entries_no_update
BEFORE UPDATE ON original_text_entries
BEGIN
    SELECT RAISE(ABORT, 'original text entries are immutable');
END;

CREATE TRIGGER original_text_entries_no_delete
BEFORE DELETE ON original_text_entries
BEGIN
    SELECT RAISE(ABORT, 'original text entries are immutable');
END;

CREATE TABLE text_entry_revisions (
    id TEXT PRIMARY KEY,
    original_text_entry_id TEXT NOT NULL REFERENCES original_text_entries(id),
    revised_text TEXT NOT NULL CHECK (length(trim(revised_text)) > 0),
    created_at TEXT NOT NULL
);
CREATE INDEX idx_text_revisions_entry
    ON text_entry_revisions(original_text_entry_id, created_at);

CREATE TRIGGER text_entry_revisions_no_update
BEFORE UPDATE ON text_entry_revisions
BEGIN
    SELECT RAISE(ABORT, 'text entry revisions are append-only');
END;

CREATE TRIGGER text_entry_revisions_no_delete
BEFORE DELETE ON text_entry_revisions
BEGIN
    SELECT RAISE(ABORT, 'text entry revisions are append-only');
END;

-- Application preference only: it selects the initially opened composer and
-- never restricts which modalities one reflection may contain.
CREATE TABLE capture_preferences (
    singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
    default_mode TEXT NOT NULL CHECK (default_mode IN ('voice', 'text')),
    updated_at TEXT NOT NULL
);
INSERT INTO capture_preferences(singleton_id, default_mode, updated_at)
VALUES (1, 'voice', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));
""",
    ),
    Migration(
        version=4,
        name="append_only_transcription_jobs",
        sql=r"""
CREATE TABLE transcription_attempts (
    id TEXT PRIMARY KEY,
    original_reflection_id TEXT NOT NULL REFERENCES original_reflections(id),
    attempt_number INTEGER NOT NULL CHECK (attempt_number >= 1),
    retry_of_attempt_id TEXT REFERENCES transcription_attempts(id),
    adapter_id TEXT NOT NULL CHECK (length(trim(adapter_id)) > 0),
    adapter_version TEXT,
    model_id TEXT,
    configuration_json TEXT NOT NULL DEFAULT '{}',
    input_audio_sha256 TEXT NOT NULL CHECK (length(input_audio_sha256) = 64),
    input_audio_byte_length INTEGER NOT NULL CHECK (input_audio_byte_length >= 0),
    status TEXT NOT NULL CHECK (status IN (
        'queued', 'running', 'cancel_requested', 'succeeded',
        'failed', 'cancelled', 'interrupted'
    )),
    failure_code TEXT CHECK (
        failure_code IS NULL OR length(failure_code) <= 128
    ),
    failure_message TEXT CHECK (
        failure_message IS NULL OR length(failure_message) <= 2000
    ),
    created_at TEXT NOT NULL,
    started_at TEXT,
    cancel_requested_at TEXT,
    finished_at TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (original_reflection_id, attempt_number),
    CHECK (
        (attempt_number = 1 AND retry_of_attempt_id IS NULL)
        OR (attempt_number > 1 AND retry_of_attempt_id IS NOT NULL)
    ),
    CHECK (
        (status IN ('failed', 'interrupted')
            AND failure_code IS NOT NULL AND failure_message IS NOT NULL)
        OR (status NOT IN ('failed', 'interrupted')
            AND failure_code IS NULL AND failure_message IS NULL)
    ),
    CHECK (
        (status IN ('succeeded', 'failed', 'cancelled', 'interrupted'))
        = (finished_at IS NOT NULL)
    ),
    CHECK (status <> 'running' OR started_at IS NOT NULL),
    CHECK (
        status <> 'cancel_requested'
        OR (started_at IS NOT NULL AND cancel_requested_at IS NOT NULL)
    )
);
CREATE INDEX idx_transcription_attempts_original
    ON transcription_attempts(original_reflection_id, attempt_number DESC);
CREATE UNIQUE INDEX idx_transcription_one_active
    ON transcription_attempts(original_reflection_id)
    WHERE status IN ('queued', 'running', 'cancel_requested');

CREATE TABLE transcription_results (
    id TEXT PRIMARY KEY,
    attempt_id TEXT NOT NULL UNIQUE REFERENCES transcription_attempts(id),
    raw_transcript TEXT NOT NULL,
    detected_language TEXT,
    result_format TEXT NOT NULL DEFAULT 'plain_text_v1',
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TRIGGER transcription_attempts_no_delete
BEFORE DELETE ON transcription_attempts
BEGIN
    SELECT RAISE(ABORT, 'transcription attempts are append-preserved');
END;

CREATE TRIGGER transcription_attempts_identity_immutable
BEFORE UPDATE ON transcription_attempts
WHEN NEW.id IS NOT OLD.id
 OR NEW.original_reflection_id IS NOT OLD.original_reflection_id
 OR NEW.attempt_number IS NOT OLD.attempt_number
 OR NEW.retry_of_attempt_id IS NOT OLD.retry_of_attempt_id
 OR NEW.adapter_id IS NOT OLD.adapter_id
 OR NEW.adapter_version IS NOT OLD.adapter_version
 OR NEW.model_id IS NOT OLD.model_id
 OR NEW.configuration_json IS NOT OLD.configuration_json
 OR NEW.input_audio_sha256 IS NOT OLD.input_audio_sha256
 OR NEW.input_audio_byte_length IS NOT OLD.input_audio_byte_length
 OR NEW.created_at IS NOT OLD.created_at
BEGIN
    SELECT RAISE(ABORT, 'transcription attempt identity is immutable');
END;

CREATE TRIGGER transcription_attempts_require_transition
BEFORE UPDATE ON transcription_attempts
WHEN NEW.status = OLD.status
BEGIN
    SELECT RAISE(ABORT, 'transcription attempt update requires a state transition');
END;

CREATE TRIGGER transcription_attempts_transition_guard
BEFORE UPDATE OF status ON transcription_attempts
WHEN NOT (
    (OLD.status = 'queued' AND NEW.status IN (
        'running', 'cancelled', 'failed', 'interrupted'
    ))
 OR (OLD.status = 'running' AND NEW.status IN (
        'cancel_requested', 'succeeded', 'failed', 'interrupted'
    ))
 OR (OLD.status = 'cancel_requested' AND NEW.status IN (
        'cancelled', 'interrupted'
    ))
)
BEGIN
    SELECT RAISE(ABORT, 'invalid transcription state transition');
END;

CREATE TRIGGER transcription_attempts_retry_guard
BEFORE INSERT ON transcription_attempts
WHEN NEW.retry_of_attempt_id IS NOT NULL
 AND NOT EXISTS (
    SELECT 1
    FROM transcription_attempts AS prior
    WHERE prior.id = NEW.retry_of_attempt_id
      AND prior.original_reflection_id = NEW.original_reflection_id
      AND prior.attempt_number + 1 = NEW.attempt_number
      AND prior.status IN ('succeeded', 'failed', 'cancelled', 'interrupted')
 )
BEGIN
    SELECT RAISE(ABORT, 'retry must follow a terminal attempt for the same audio');
END;

CREATE TRIGGER transcription_results_running_only
BEFORE INSERT ON transcription_results
WHEN COALESCE(
    (SELECT status FROM transcription_attempts WHERE id = NEW.attempt_id),
    ''
) <> 'running'
BEGIN
    SELECT RAISE(ABORT, 'transcription result requires a running attempt');
END;

CREATE TRIGGER transcription_success_requires_result
BEFORE UPDATE OF status ON transcription_attempts
WHEN NEW.status = 'succeeded'
 AND NOT EXISTS (
    SELECT 1 FROM transcription_results WHERE attempt_id = OLD.id
 )
BEGIN
    SELECT RAISE(ABORT, 'successful transcription requires an immutable result');
END;

CREATE TRIGGER transcription_non_success_has_no_result
BEFORE UPDATE OF status ON transcription_attempts
WHEN NEW.status IN ('failed', 'cancelled', 'interrupted')
 AND EXISTS (
    SELECT 1 FROM transcription_results WHERE attempt_id = OLD.id
 )
BEGIN
    SELECT RAISE(ABORT, 'non-successful transcription cannot retain a result');
END;

CREATE TRIGGER transcription_results_no_update
BEFORE UPDATE ON transcription_results
BEGIN
    SELECT RAISE(ABORT, 'transcription results are immutable');
END;

CREATE TRIGGER transcription_results_no_delete
BEFORE DELETE ON transcription_results
BEGIN
    SELECT RAISE(ABORT, 'transcription results are immutable');
END;

CREATE TRIGGER learner_revisions_no_update
BEFORE UPDATE ON learner_revisions
BEGIN
    SELECT RAISE(ABORT, 'learner transcript revisions are append-only');
END;

CREATE TRIGGER learner_revisions_no_delete
BEFORE DELETE ON learner_revisions
BEGIN
    SELECT RAISE(ABORT, 'learner transcript revisions are append-only');
END;
""",
    ),
)

MIGRATIONS += (
    Migration(
        version=5,
        name="playlist_removal_preserves_evidence",
        sql="ALTER TABLE video_sources ADD COLUMN playlist_removed_at TEXT;",
    ),
)

MIGRATIONS += (Migration(version=6, name="frame_markup_versions", sql="""
CREATE TABLE frame_markups (
    id TEXT PRIMARY KEY,
    reflection_id TEXT NOT NULL REFERENCES reflections(id),
    asset_id TEXT NOT NULL REFERENCES assets(id),
    strokes_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX frame_markups_reflection ON frame_markups(reflection_id);
CREATE TRIGGER frame_markups_no_update BEFORE UPDATE ON frame_markups
BEGIN SELECT RAISE(ABORT, 'frame markups are append-only'); END;
CREATE TRIGGER frame_markups_no_delete BEFORE DELETE ON frame_markups
BEGIN SELECT RAISE(ABORT, 'frame markups are append-only'); END;
"""),)

MIGRATIONS += (Migration(version=7, name="screenshot_topic_groups", sql="""
CREATE TABLE screenshot_groups (
    id TEXT PRIMARY KEY, course_id TEXT NOT NULL REFERENCES courses(id),
    title TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE screenshot_group_members (
    reflection_id TEXT PRIMARY KEY REFERENCES reflections(id),
    group_id TEXT NOT NULL REFERENCES screenshot_groups(id)
);
"""),)

MIGRATIONS += (Migration(version=8, name="screenshot_topic_description", sql="""
ALTER TABLE screenshot_groups ADD COLUMN description TEXT NOT NULL DEFAULT '';
"""),)

# Reserve this number to keep screenshot notes at schema version 10.
MIGRATIONS += (Migration(version=9, name="reserved", sql=""),)

MIGRATIONS += (Migration(version=10, name="screenshot_note_versions", sql="""
CREATE TABLE screenshot_note_versions (
    id TEXT PRIMARY KEY,
    reflection_id TEXT NOT NULL REFERENCES reflections(id),
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX screenshot_note_reflection ON screenshot_note_versions(reflection_id);
"""),)

LATEST_SCHEMA_VERSION = MIGRATIONS[-1].version


def apply_migrations(connection: sqlite3.Connection) -> None:
    """Apply all pending migrations, each in one exclusive transaction."""

    current = connection.execute("PRAGMA user_version").fetchone()[0]
    if current > LATEST_SCHEMA_VERSION:
        raise RuntimeError(
            f"database schema {current} is newer than supported "
            f"{LATEST_SCHEMA_VERSION}"
        )

    for migration in MIGRATIONS:
        if migration.version <= current:
            continue
        applied_at = connection.execute(
            "SELECT strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"
        ).fetchone()[0]
        script = (
            "BEGIN EXCLUSIVE;\n"
            + migration.sql
            + "\nINSERT INTO schema_migrations(version, name, applied_at) "
            + f"VALUES ({migration.version}, '{migration.name}', '{applied_at}');\n"
            + f"PRAGMA user_version = {migration.version};\n"
            + "COMMIT;"
        )
        try:
            connection.executescript(script)
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        current = migration.version
