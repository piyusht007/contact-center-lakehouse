"""Bronze schemas shared by both engines (JSON landing -> typed bronze)."""

from __future__ import annotations

# column -> (duckdb type, spark DDL type)
EVENT_SCHEMA: dict[str, tuple[str, str]] = {
    "event_id": ("VARCHAR", "STRING"),
    "event_type": ("VARCHAR", "STRING"),
    "event_ts": ("VARCHAR", "STRING"),
    "enqueued_ts": ("VARCHAR", "STRING"),
    "conversation_id": ("VARCHAR", "STRING"),
    "session_id": ("VARCHAR", "STRING"),
    "session_seq": ("BIGINT", "BIGINT"),
    "channel": ("VARCHAR", "STRING"),
    "queue_id": ("VARCHAR", "STRING"),
    "agent_id": ("VARCHAR", "STRING"),
    "end_reason": ("VARCHAR", "STRING"),
    "csat_score": ("BIGINT", "BIGINT"),
    "customer_id": ("VARCHAR", "STRING"),
}

AGENT_SCHEMA: dict[str, tuple[str, str]] = {
    "agent_id": ("VARCHAR", "STRING"),
    "agent_name": ("VARCHAR", "STRING"),
    "team": ("VARCHAR", "STRING"),
    "site": ("VARCHAR", "STRING"),
    "tier": ("BIGINT", "BIGINT"),
    "hire_date": ("VARCHAR", "STRING"),
    "skills": ("VARCHAR", "STRING"),
    "is_active": ("BOOLEAN", "BOOLEAN"),
    "updated_ts": ("VARCHAR", "STRING"),
}

QUEUE_SCHEMA: dict[str, tuple[str, str]] = {
    "queue_id": ("VARCHAR", "STRING"),
    "queue_name": ("VARCHAR", "STRING"),
    "channel": ("VARCHAR", "STRING"),
    "line_of_business": ("VARCHAR", "STRING"),
    "sl_threshold_seconds": ("BIGINT", "BIGINT"),
    "sl_target": ("DOUBLE", "DOUBLE"),
    "updated_ts": ("VARCHAR", "STRING"),
}

# bronze table -> (landing sub-path glob, schema)
BRONZE_SOURCES: dict[str, tuple[str, dict[str, tuple[str, str]]]] = {
    "bronze_events": ("events/*/*.jsonl", EVENT_SCHEMA),
    "bronze_agents": ("reference/agents.jsonl", AGENT_SCHEMA),
    "bronze_queues": ("reference/queues.jsonl", QUEUE_SCHEMA),
}


def spark_ddl(schema: dict[str, tuple[str, str]]) -> str:
    return ", ".join(f"{col} {types[1]}" for col, types in schema.items())
