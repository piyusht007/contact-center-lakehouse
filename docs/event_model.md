# Event model (synthetic)

The generator emulates a **generic** multichannel contact-center platform that
streams interaction events. Names and semantics are deliberately vendor-neutral
and are not taken from any product's internal schema.

## Entities

- **Conversation** — one customer contact on one channel (`voice` or `chat`).
- **Session** — one queue leg of a conversation. A transfer ends the current
  session and starts a new one (`session_seq + 1`) in the target queue.
- **Queue** — routing target with a service-level threshold (seconds) and target (%).
- **Agent** — handles sessions for the queues in their `skills`.

## Event types

| event_type | Level | Key fields | Meaning |
|---|---|---|---|
| `conversation_started` | conversation | `channel`, `queue_id`, `customer_id` | contact arrives |
| `session_queued` | session | `queue_id`, `session_seq` | session waits in a queue |
| `agent_answered` | session | `agent_id` | agent accepts the session |
| `session_ended` | session | `end_reason` ∈ `completed`/`transferred`/`abandoned` | leg ends |
| `wrapup_completed` | session | `agent_id` | after-contact work done |
| `conversation_ended` | conversation | `end_reason` ∈ `resolved`/`abandoned` | contact ends |
| `survey_submitted` | conversation | `csat_score` 1–5 | optional post-contact survey |

Every record also carries `event_id` (UUID), `event_ts` (business time, UTC) and
`enqueued_ts` (when the platform delivered it — drives the `ingest_date` partition).

## Simulation rules

- Arrivals follow an intraday curve (07:00–21:00) and per-queue volume weights,
  ±15% daily volume noise.
- Wait ~ Exponential(queue mean); customer patience ~ Exponential(queue mean).
  If wait ≥ patience the session is **abandoned** at the patience time.
- Talk time ~ LogNormal(queue mean, σ=0.5), min 30 s; wrap-up 15–120 s.
- Transfer probability 12% per answered session (max 3 legs), to a configured
  target queue on the same channel.
- 35% of non-abandoned conversations answer a survey; the score degrades with
  transfers and service-level breaches.

## Delivery problems injected on purpose

| Problem | Default rate | Handled in |
|---|---|---|
| Duplicate delivery (same `event_id`, later `enqueued_ts`) | 1% | `silver_events` (keep earliest delivery) |
| Late arrival (delivered 1–6 h after `event_ts`) | 2% | event-time logic everywhere; lands in a later `ingest_date` partition |
| Malformed (missing `conversation_id` / unknown `event_type`) | 0.2% | `silver_quarantine` |
| Reference change (agent moves team mid-period) | 2 agents | `silver_agents` (latest record wins) |

The generator also records **ground-truth KPI counters** per date × queue in
`manifest.json`; `tests/test_kpi_parity.py` checks gold against them.
