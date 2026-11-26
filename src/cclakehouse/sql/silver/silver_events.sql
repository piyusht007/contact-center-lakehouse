-- silver_events: typed, validated and de-duplicated event log.
-- Grain: one row per unique event_id.
-- * Bronze is at-least-once: the same event_id can arrive more than once.
--   Keep the earliest delivery (by enqueued_ts, then source file).
-- * Rows failing validation are routed to silver_quarantine instead.
WITH typed AS (
    SELECT
        event_id,
        lower(trim(event_type)) AS event_type,
        TRY_CAST(event_ts AS TIMESTAMP) AS event_ts,
        TRY_CAST(enqueued_ts AS TIMESTAMP) AS enqueued_ts,
        conversation_id,
        session_id,
        CAST(session_seq AS INT) AS session_seq,
        lower(channel) AS channel,
        queue_id,
        agent_id,
        lower(end_reason) AS end_reason,
        CAST(csat_score AS INT) AS csat_score,
        customer_id,
        _source_file
    FROM bronze_events
),
valid AS (
    SELECT *
    FROM typed
    WHERE event_id IS NOT NULL
      AND conversation_id IS NOT NULL
      AND event_ts IS NOT NULL
      AND event_type IN (
          'conversation_started', 'session_queued', 'agent_answered',
          'session_ended', 'wrapup_completed', 'conversation_ended', 'survey_submitted'
      )
),
ranked AS (
    SELECT
        v.*,
        ROW_NUMBER() OVER (
            PARTITION BY v.event_id ORDER BY v.enqueued_ts, v._source_file
        ) AS delivery_rank
    FROM valid v
)
SELECT
    event_id,
    event_type,
    event_ts,
    enqueued_ts,
    conversation_id,
    session_id,
    session_seq,
    channel,
    queue_id,
    agent_id,
    end_reason,
    csat_score,
    customer_id
FROM ranked
WHERE delivery_rank = 1
