-- fact_conversation: grain = one customer conversation (1..n sessions).
SELECT
    conversation_id,
    cc_date_key(conversation_date) AS date_key,
    customer_id,
    channel,
    first_queue_id,
    final_queue_id,
    COALESCE(final_agent_id, 'UNASSIGNED') AS final_agent_id,
    outcome,
    started_ts,
    ended_ts,
    session_count,
    transfer_count,
    total_wait_seconds,
    total_handle_seconds,
    duration_seconds,
    CASE WHEN is_abandoned THEN 1 ELSE 0 END AS abandoned_flag,
    CASE WHEN transfer_count > 0 THEN 1 ELSE 0 END AS transferred_flag,
    CASE WHEN csat_score IS NOT NULL THEN 1 ELSE 0 END AS csat_responded_flag,
    csat_score
FROM silver_conversations
