CREATE TABLE callops.notification_deliveries (
    id uuid PRIMARY KEY,
    recording_id uuid NOT NULL REFERENCES callops.recordings ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('CLASSIFICATION_PENDING', 'REVIEW_READY')),
    attempt_id uuid NOT NULL,
    attempts integer NOT NULL CHECK (attempts BETWEEN 1 AND 3),
    sent_count integer NOT NULL CHECK (sent_count BETWEEN 0 AND 3),
    retry_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('CLAIMED', 'SENT', 'FAILED', 'UNKNOWN')),
    UNIQUE (recording_id, kind)
);
