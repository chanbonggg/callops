-- Provider-neutral mirror columns and an in-flight sync marker. Additive only:
-- existing rows become provider='mock' and positional inserts keep working.
ALTER TABLE callops.mock_calendar_events
    ADD COLUMN provider text NOT NULL DEFAULT 'mock' CHECK (provider IN ('mock', 'google')),
    ADD COLUMN calendar_id text,
    ADD COLUMN etag text,
    ADD COLUMN fetched_at timestamptz;

ALTER TABLE callops.calendar_deliveries
    ADD COLUMN sync_attempt uuid,
    ADD COLUMN sync_lease_until timestamptz,
    ADD COLUMN sync_intent jsonb,
    ADD CONSTRAINT calendar_deliveries_sync_marker_complete CHECK (
        (sync_attempt IS NULL) = (sync_lease_until IS NULL) AND (sync_attempt IS NULL) = (sync_intent IS NULL));
