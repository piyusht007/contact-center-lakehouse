-- silver_queues: current state of each queue (latest reference record wins, SCD type 1).
WITH ranked AS (
    SELECT
        queue_id,
        queue_name,
        lower(channel) AS channel,
        line_of_business,
        CAST(sl_threshold_seconds AS INT) AS sl_threshold_seconds,
        CAST(sl_target AS DOUBLE) AS sl_target,
        TRY_CAST(updated_ts AS TIMESTAMP) AS updated_ts,
        ROW_NUMBER() OVER (
            PARTITION BY queue_id ORDER BY TRY_CAST(updated_ts AS TIMESTAMP) DESC
        ) AS rn
    FROM bronze_queues
    WHERE queue_id IS NOT NULL
)
SELECT
    queue_id,
    queue_name,
    channel,
    line_of_business,
    sl_threshold_seconds,
    sl_target,
    updated_ts
FROM ranked
WHERE rn = 1
