-- silver_agents: current state of each agent (latest reference record wins, SCD type 1).
WITH ranked AS (
    SELECT
        agent_id,
        agent_name,
        team,
        site,
        CAST(tier AS INT) AS tier,
        TRY_CAST(hire_date AS DATE) AS hire_date,
        skills,
        CAST(is_active AS BOOLEAN) AS is_active,
        TRY_CAST(updated_ts AS TIMESTAMP) AS updated_ts,
        ROW_NUMBER() OVER (
            PARTITION BY agent_id ORDER BY TRY_CAST(updated_ts AS TIMESTAMP) DESC
        ) AS rn
    FROM bronze_agents
    WHERE agent_id IS NOT NULL
)
SELECT
    agent_id,
    agent_name,
    team,
    site,
    tier,
    hire_date,
    skills,
    is_active,
    updated_ts
FROM ranked
WHERE rn = 1
