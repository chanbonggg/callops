-- Keep historical duration fields and approval snapshots readable across upgrades.
ALTER TABLE callops.schedule_candidates
    DROP CONSTRAINT schedule_candidates_check1,
    DROP CONSTRAINT schedule_candidates_check2,
    ADD CONSTRAINT schedule_candidates_approval_time_check CHECK (
        status NOT IN ('AWAITING_APPROVAL', 'APPROVED') OR start_at IS NOT NULL
    );

ALTER TABLE callops.schedules
    DROP CONSTRAINT manual_schedules_check,
    ADD CONSTRAINT schedules_content_check CHECK (
        (deleted_at IS NULL AND title IS NOT NULL AND start_at IS NOT NULL
            AND (end_at IS NULL OR end_at > start_at))
        OR (deleted_at IS NOT NULL AND title IS NULL AND start_at IS NULL AND end_at IS NULL)
    );

ALTER TABLE callops.mock_calendar_events
    DROP CONSTRAINT mock_calendar_events_check,
    ADD CONSTRAINT mock_calendar_events_content_check CHECK (
        (title IS NULL AND start_at IS NULL AND end_at IS NULL)
        OR (NOT deleted AND title IS NOT NULL AND char_length(title) BETWEEN 1 AND 160
            AND btrim(title) <> '' AND start_at IS NOT NULL AND (end_at IS NULL OR end_at > start_at))
    );

ALTER TABLE callops.tasks
    ADD COLUMN due_date date,
    ADD CONSTRAINT tasks_deadline_check CHECK (
        due_date IS NULL OR (due_at IS NULL AND deleted_at IS NULL)
    );

ALTER TABLE callops.task_candidates
    ADD COLUMN due_date date,
    ADD CONSTRAINT task_candidates_deadline_check CHECK (due_date IS NULL OR due_at IS NULL);
