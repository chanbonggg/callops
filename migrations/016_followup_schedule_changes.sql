ALTER TABLE callops.schedule_candidates
    ADD COLUMN is_reschedule boolean NOT NULL DEFAULT false,
    ADD COLUMN previous_start_at timestamptz,
    ADD CHECK (is_reschedule OR previous_start_at IS NULL),
    DROP CONSTRAINT schedule_candidates_logical_item_id_recording_id_fkey,
    ADD COLUMN schedule_owner_recording_id uuid GENERATED ALWAYS AS (
        CASE WHEN NOT is_reschedule THEN recording_id END
    ) STORED,
    ADD FOREIGN KEY (logical_item_id) REFERENCES callops.schedules (id),
    ADD FOREIGN KEY (logical_item_id, schedule_owner_recording_id) REFERENCES callops.schedules (id, recording_id);

ALTER TABLE callops.schedules
    ADD COLUMN last_reschedule_recording_id uuid REFERENCES callops.recordings,
    ADD CHECK (last_reschedule_recording_id IS NULL OR (source = 'call' AND deleted_at IS NULL));

CREATE INDEX schedules_last_reschedule_recording ON callops.schedules (last_reschedule_recording_id)
    WHERE last_reschedule_recording_id IS NOT NULL;
