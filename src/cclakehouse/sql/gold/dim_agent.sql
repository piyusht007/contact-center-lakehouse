-- dim_agent: current agent attributes plus an 'UNASSIGNED' member so that
-- abandoned sessions (never answered) still join to the dimension.
SELECT
    agent_id,
    agent_name,
    team,
    site,
    tier,
    hire_date,
    skills,
    is_active
FROM silver_agents
UNION ALL
SELECT
    'UNASSIGNED' AS agent_id,
    '(Unassigned)' AS agent_name,
    '(None)' AS team,
    '(None)' AS site,
    CAST(NULL AS INT) AS tier,
    CAST(NULL AS DATE) AS hire_date,
    CAST(NULL AS STRING) AS skills,
    FALSE AS is_active
