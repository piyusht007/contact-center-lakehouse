-- silver_quarantine: bronze rows rejected by silver validation, with a reason.
-- Kept (not dropped) so data-quality issues are observable and replayable.
SELECT
    event_id,
    event_type,
    event_ts,
    enqueued_ts,
    conversation_id,
    session_id,
    _source_file,
    CASE
        WHEN event_id IS NULL THEN 'missing_event_id'
        WHEN conversation_id IS NULL THEN 'missing_conversation_id'
        WHEN TRY_CAST(event_ts AS TIMESTAMP) IS NULL THEN 'invalid_event_ts'
        ELSE 'unknown_event_type'
    END AS reject_reason
FROM bronze_events
WHERE event_id IS NULL
   OR conversation_id IS NULL
   OR TRY_CAST(event_ts AS TIMESTAMP) IS NULL
   OR lower(trim(event_type)) NOT IN (
       'conversation_started', 'session_queued', 'agent_answered',
       'session_ended', 'wrapup_completed', 'conversation_ended', 'survey_submitted'
   )
