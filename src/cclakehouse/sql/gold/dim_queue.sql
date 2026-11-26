-- dim_queue: queue attributes incl. service-level threshold and target.
SELECT
    queue_id,
    queue_name,
    channel,
    line_of_business,
    sl_threshold_seconds,
    sl_target
FROM silver_queues
