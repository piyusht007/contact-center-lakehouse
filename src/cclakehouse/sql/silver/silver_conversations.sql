-- silver_conversations: one row per customer conversation (spans 1..n sessions).
WITH conv_events AS (
    SELECT
        conversation_id,
        MIN(CASE WHEN event_type = 'conversation_started' THEN event_ts END) AS started_ts,
        MAX(CASE WHEN event_type = 'conversation_ended' THEN event_ts END) AS ended_ts,
        MAX(CASE WHEN event_type = 'conversation_started' THEN channel END) AS channel,
        MAX(CASE WHEN event_type = 'conversation_started' THEN customer_id END) AS customer_id,
        MAX(CASE WHEN event_type = 'conversation_ended' THEN end_reason END) AS outcome,
        MAX(CASE WHEN event_type = 'survey_submitted' THEN csat_score END) AS csat_score
    FROM silver_events
    GROUP BY conversation_id
),
sess AS (
    SELECT
        conversation_id,
        CAST(COUNT(*) AS INT) AS session_count,
        CAST(SUM(CASE WHEN is_transferred THEN 1 ELSE 0 END) AS INT) AS transfer_count,
        MAX(CASE WHEN session_seq = 1 THEN queue_id END) AS first_queue_id,
        MAX(CASE WHEN is_final_session THEN queue_id END) AS final_queue_id,
        MAX(CASE WHEN is_final_session THEN agent_id END) AS final_agent_id,
        CAST(SUM(wait_seconds) AS BIGINT) AS total_wait_seconds,
        CAST(SUM(COALESCE(handle_seconds, 0)) AS BIGINT) AS total_handle_seconds,
        MAX(CASE WHEN is_abandoned THEN 1 ELSE 0 END) = 1 AS is_abandoned
    FROM silver_sessions
    GROUP BY conversation_id
)
SELECT
    c.conversation_id,
    c.customer_id,
    c.channel,
    c.started_ts,
    c.ended_ts,
    CAST(c.started_ts AS DATE) AS conversation_date,
    c.outcome,
    s.session_count,
    s.transfer_count,
    s.first_queue_id,
    s.final_queue_id,
    s.final_agent_id,
    s.total_wait_seconds,
    s.total_handle_seconds,
    cc_epoch_s(c.ended_ts) - cc_epoch_s(c.started_ts) AS duration_seconds,
    s.is_abandoned,
    c.csat_score
FROM conv_events c
LEFT JOIN sess s
    ON c.conversation_id = s.conversation_id
