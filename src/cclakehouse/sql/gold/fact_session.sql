-- fact_session: grain = one session (queue leg). Additive 0/1 flags and second
-- counters so every KPI is a ratio of sums (safe to re-aggregate at any level).
SELECT
    s.session_id,
    s.conversation_id,
    s.session_seq,
    cc_date_key(s.session_date) AS date_key,
    s.queue_id,
    COALESCE(s.agent_id, 'UNASSIGNED') AS agent_id,
    s.channel,
    s.end_reason,
    s.queued_ts,
    s.answered_ts,
    s.ended_ts,
    s.wait_seconds,
    s.talk_seconds,
    s.wrap_seconds,
    s.handle_seconds,
    CASE WHEN s.is_answered THEN s.wait_seconds END AS answer_wait_seconds,
    CASE WHEN s.is_answered THEN 1 ELSE 0 END AS answered_flag,
    CASE WHEN s.is_abandoned THEN 1 ELSE 0 END AS abandoned_flag,
    CASE WHEN s.is_transferred THEN 1 ELSE 0 END AS transferred_flag,
    CASE WHEN s.is_answered_within_sl THEN 1 ELSE 0 END AS answered_within_sl_flag,
    CASE WHEN s.is_final_session THEN 1 ELSE 0 END AS final_session_flag,
    -- CSAT is attributed to the final session of the conversation.
    CASE WHEN s.is_final_session THEN c.csat_score END AS csat_score
FROM silver_sessions s
LEFT JOIN silver_conversations c
    ON s.conversation_id = c.conversation_id
