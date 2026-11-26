-- dim_date: calendar dimension for every date that appears in the facts.
-- (Power BI time intelligence needs a contiguous calendar; the synthetic data is
-- contiguous. For sparse real data, generate a full calendar instead.)
WITH dates AS (
    SELECT session_date AS d FROM silver_sessions
    UNION
    SELECT conversation_date AS d FROM silver_conversations
)
SELECT
    cc_date_key(d) AS date_key,
    d AS calendar_date,
    CAST(year(d) AS INT) AS year,
    CAST(quarter(d) AS INT) AS quarter,
    CAST(month(d) AS INT) AS month,
    CASE CAST(month(d) AS INT)
        WHEN 1 THEN 'January' WHEN 2 THEN 'February' WHEN 3 THEN 'March'
        WHEN 4 THEN 'April' WHEN 5 THEN 'May' WHEN 6 THEN 'June'
        WHEN 7 THEN 'July' WHEN 8 THEN 'August' WHEN 9 THEN 'September'
        WHEN 10 THEN 'October' WHEN 11 THEN 'November' ELSE 'December'
    END AS month_name,
    CAST(dayofmonth(d) AS INT) AS day_of_month,
    cc_iso_dow(d) AS iso_day_of_week,
    CASE cc_iso_dow(d)
        WHEN 1 THEN 'Monday' WHEN 2 THEN 'Tuesday' WHEN 3 THEN 'Wednesday'
        WHEN 4 THEN 'Thursday' WHEN 5 THEN 'Friday' WHEN 6 THEN 'Saturday'
        ELSE 'Sunday'
    END AS day_name,
    cc_iso_dow(d) >= 6 AS is_weekend
FROM dates
WHERE d IS NOT NULL
