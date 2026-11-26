-- silver_sessions: one row per session (= one queue leg of a conversation).
-- A transfer ends the current session and starts a new one in the target queue.
-- Durations are derived from event timestamps (seconds):
--   wait   = answered (or ended, if abandoned) - queued
--   talk   = ended - answered
--   wrap   = wrapup_completed - ended
--   handle = talk + wrap
WITH pivoted AS (
    SELECT
        session_id,
        MAX(conversation_id) AS conversation_id,
        MAX(channel) AS channel,
        MAX(session_seq) AS session_seq,
        MAX(CASE WHEN event_type = 'session_queued' THEN queue_id END) AS queue_id,
        MIN(CASE WHEN event_type = 'session_queued' THEN event_ts END) AS queued_ts,
        MIN(CASE WHEN event_type = 'agent_answered' THEN event_ts END) AS answered_ts,
        MAX(CASE WHEN event_type = 'agent_answered' THEN agent_id END) AS agent_id,
        MIN(CASE WHEN event_type = 'session_ended' THEN event_ts END) AS ended_ts,
        MAX(CASE WHEN event_type = 'session_ended' THEN end_reason END) AS end_reason,
        MIN(CASE WHEN event_type = 'wrapup_completed' THEN event_ts END) AS wrapup_ts
    FROM silver_events
    WHERE session_id IS NOT NULL
    GROUP BY session_id
),
measured AS (
    SELECT
        p.*,
        cc_epoch_s(COALESCE(p.answered_ts, p.ended_ts)) - cc_epoch_s(p.queued_ts) AS wait_seconds,
        CASE WHEN p.answered_ts IS NOT NULL
            THEN cc_epoch_s(p.ended_ts) - cc_epoch_s(p.answered_ts) END AS talk_seconds,
        CASE WHEN p.answered_ts IS NOT NULL
            THEN cc_epoch_s(COALESCE(p.wrapup_ts, p.ended_ts)) - cc_epoch_s(p.ended_ts)
        END AS wrap_seconds
    FROM pivoted p
)
SELECT
    m.session_id,
    m.conversation_id,
    m.session_seq,
    m.channel,
    m.queue_id,
    m.agent_id,
    m.queued_ts,
    m.answered_ts,
    m.ended_ts,
    m.wrapup_ts,
    m.end_reason,
    CAST(m.queued_ts AS DATE) AS session_date,
    m.wait_seconds,
    m.talk_seconds,
    m.wrap_seconds,
    m.talk_seconds + m.wrap_seconds AS handle_seconds,
    m.answered_ts IS NOT NULL AS is_answered,
    COALESCE(m.end_reason = 'abandoned', FALSE) AS is_abandoned,
    COALESCE(m.end_reason = 'transferred', FALSE) AS is_transferred,
    COALESCE(
        m.answered_ts IS NOT NULL AND m.wait_seconds <= q.sl_threshold_seconds, FALSE
    ) AS is_answered_within_sl,
    m.session_seq = MAX(m.session_seq) OVER (PARTITION BY m.conversation_id) AS is_final_session
FROM measured m
LEFT JOIN silver_queues q
    ON m.queue_id = q.queue_id
