-- kpi_daily: grain = date x queue x channel. Stores numerators and denominators
-- (additive) alongside the ratios, so consumers can re-aggregate correctly.
-- Definitions (see README "KPI definitions"):
--   AHT             = handle_seconds_total / answered
--   ASA             = answer_wait_seconds_total / answered
--   abandon_rate    = abandoned / offered
--   transfer_rate   = transferred / answered
--   service_level   = answered_within_sl / offered
--   csat_avg        = csat_score_total / csat_responses
WITH agg AS (
    SELECT
        date_key,
        queue_id,
        channel,
        CAST(COUNT(*) AS BIGINT) AS offered,
        CAST(SUM(answered_flag) AS BIGINT) AS answered,
        CAST(SUM(abandoned_flag) AS BIGINT) AS abandoned,
        CAST(SUM(transferred_flag) AS BIGINT) AS transferred,
        CAST(SUM(answered_within_sl_flag) AS BIGINT) AS answered_within_sl,
        CAST(SUM(COALESCE(handle_seconds, 0)) AS BIGINT) AS handle_seconds_total,
        CAST(SUM(COALESCE(answer_wait_seconds, 0)) AS BIGINT) AS answer_wait_seconds_total,
        CAST(SUM(COALESCE(csat_score, 0)) AS BIGINT) AS csat_score_total,
        CAST(SUM(CASE WHEN csat_score IS NOT NULL THEN 1 ELSE 0 END) AS BIGINT) AS csat_responses
    FROM fact_session
    GROUP BY date_key, queue_id, channel
)
SELECT
    date_key,
    queue_id,
    channel,
    offered,
    answered,
    abandoned,
    transferred,
    answered_within_sl,
    handle_seconds_total,
    answer_wait_seconds_total,
    csat_score_total,
    csat_responses,
    CAST(handle_seconds_total AS DOUBLE) / NULLIF(answered, 0) AS aht_seconds,
    CAST(answer_wait_seconds_total AS DOUBLE) / NULLIF(answered, 0) AS asa_seconds,
    CAST(abandoned AS DOUBLE) / NULLIF(offered, 0) AS abandon_rate,
    CAST(transferred AS DOUBLE) / NULLIF(answered, 0) AS transfer_rate,
    CAST(answered_within_sl AS DOUBLE) / NULLIF(offered, 0) AS service_level,
    CAST(csat_score_total AS DOUBLE) / NULLIF(csat_responses, 0) AS csat_avg
FROM agg
