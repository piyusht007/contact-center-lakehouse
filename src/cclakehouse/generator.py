"""Seeded synthetic contact-center event generator.

Produces a *landing zone* that looks like what a streaming export from a
generic contact-center platform might drop into a data lake:

* ``landing/events/ingest_date=YYYY-MM-DD/events.jsonl`` - append-only
  conversation/session events (voice + chat), with realistic delivery
  problems: at-least-once duplicates, late arrivals and a few malformed rows.
* ``landing/reference/agents.jsonl`` and ``queues.jsonl`` - reference
  snapshots (agents get a later "team change" record to exercise "latest
  record wins" logic).
* ``manifest.json`` - counts plus **ground-truth KPI numerators and
  denominators** computed while simulating, used by the end-to-end parity
  tests.

Everything is fictional and generated from ``random.Random(seed)`` so the
same seed always yields byte-identical output.
"""

from __future__ import annotations

import json
import math
import random
import shutil
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

TS_FMT = "%Y-%m-%dT%H:%M:%S"

EVENT_FIELDS = (
    "event_id",
    "event_type",
    "event_ts",
    "enqueued_ts",
    "conversation_id",
    "session_id",
    "session_seq",
    "channel",
    "queue_id",
    "agent_id",
    "end_reason",
    "csat_score",
    "customer_id",
)


@dataclass(frozen=True)
class Queue:
    queue_id: str
    queue_name: str
    channel: str
    line_of_business: str
    sl_threshold_seconds: int
    sl_target: float
    volume_weight: float
    mean_wait_s: float
    mean_patience_s: float
    mean_talk_s: float
    transfer_targets: tuple[str, ...] = ()


QUEUES: tuple[Queue, ...] = (
    Queue(
        "Q-BIL-V", "Billing - Voice", "voice", "Billing", 20, 0.80, 0.22, 12, 180, 360, ("Q-RET-V",)
    ),
    Queue(
        "Q-BIL-C", "Billing - Chat", "chat", "Billing", 60, 0.80, 0.15, 35, 420, 540, ("Q-TEC-C",)
    ),
    Queue(
        "Q-TEC-V",
        "Tech Support - Voice",
        "voice",
        "Technical Support",
        30,
        0.80,
        0.20,
        20,
        240,
        600,
        ("Q-BIL-V",),
    ),
    Queue(
        "Q-TEC-C",
        "Tech Support - Chat",
        "chat",
        "Technical Support",
        90,
        0.80,
        0.18,
        55,
        600,
        900,
        ("Q-BIL-C",),
    ),
    Queue("Q-SAL-V", "Sales - Voice", "voice", "Sales", 15, 0.85, 0.15, 8, 150, 420, ("Q-BIL-V",)),
    Queue("Q-RET-V", "Retention - Voice", "voice", "Retention", 20, 0.90, 0.10, 12, 200, 480),
)

# Relative arrival intensity per hour of day (local business hours, UTC for simplicity).
HOURLY_WEIGHTS = {
    7: 2,
    8: 5,
    9: 9,
    10: 10,
    11: 10,
    12: 8,
    13: 8,
    14: 9,
    15: 9,
    16: 8,
    17: 6,
    18: 4,
    19: 3,
    20: 2,
    21: 1,
}

SITES = ("Site North", "Site South", "Remote")
TEAMS = ("Team Altair", "Team Borealis", "Team Cirrus", "Team Delta")


@dataclass
class GeneratorConfig:
    seed: int = 42
    start_date: date = date(2026, 1, 5)
    days: int = 14
    conversations_per_day: int = 400
    n_agents: int = 30
    transfer_prob: float = 0.12
    survey_prob: float = 0.35
    duplicate_rate: float = 0.01
    late_arrival_rate: float = 0.02
    malformed_rate: float = 0.002


@dataclass
class _Truth:
    offered: int = 0
    answered: int = 0
    abandoned: int = 0
    transferred: int = 0
    answered_within_sl: int = 0
    handle_seconds_total: int = 0
    answer_wait_seconds_total: int = 0
    csat_score_total: int = 0
    csat_responses: int = 0


@dataclass
class _Sim:
    rng: random.Random
    events: list[dict] = field(default_factory=list)
    truth: dict = field(default_factory=lambda: defaultdict(_Truth))
    sessions: int = 0
    conversations: int = 0


def _uuid(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def _fmt(ts: datetime) -> str:
    return ts.strftime(TS_FMT)


def _lognormal(rng: random.Random, mean: float, sigma: float = 0.5) -> float:
    mu = math.log(mean) - sigma**2 / 2
    return rng.lognormvariate(mu, sigma)


def build_agents(cfg: GeneratorConfig, rng: random.Random) -> list[dict]:
    voice = [q.queue_id for q in QUEUES if q.channel == "voice"]
    chat = [q.queue_id for q in QUEUES if q.channel == "chat"]
    agents = []
    for i in range(cfg.n_agents):
        # Round-robin guarantees every queue is staffed; extra skills are random.
        channel = "voice" if i % 5 < 3 else "chat"
        pool = voice if channel == "voice" else chat
        skills = {pool[i % len(pool)]}
        skills.update(rng.sample(pool, k=rng.randint(0, min(2, len(pool)))))
        agents.append(
            {
                "agent_id": f"A-{i + 1:03d}",
                "agent_name": f"Agent {i + 1:03d}",
                "team": TEAMS[i % len(TEAMS)],
                "site": rng.choice(SITES),
                "tier": rng.choice((1, 1, 2, 2, 3)),
                "hire_date": (cfg.start_date - timedelta(days=rng.randint(60, 2000))).isoformat(),
                "skills": ",".join(sorted(skills)),
                "is_active": True,
                "updated_ts": _fmt(
                    datetime.combine(cfg.start_date, datetime.min.time()) - timedelta(days=30)
                ),
            }
        )
    return agents


def _emit(sim: _Sim, cfg: GeneratorConfig, ts: datetime, event_type: str, **kw) -> None:
    rng = sim.rng
    if rng.random() < cfg.late_arrival_rate:
        lag = rng.randint(3600, 6 * 3600)
    else:
        lag = rng.randint(0, 120)
    event = {f: None for f in EVENT_FIELDS}
    event.update(kw)
    event.update(
        event_id=_uuid(rng),
        event_type=event_type,
        event_ts=_fmt(ts),
        enqueued_ts=_fmt(ts + timedelta(seconds=lag)),
    )
    sim.events.append(event)


def _simulate_conversation(
    sim: _Sim,
    cfg: GeneratorConfig,
    day: date,
    queues: dict[str, Queue],
    skilled: dict[str, list[str]],
) -> None:
    rng = sim.rng
    hours = list(HOURLY_WEIGHTS)
    hour = rng.choices(hours, weights=[HOURLY_WEIGHTS[h] for h in hours])[0]
    arrival = datetime.combine(day, datetime.min.time()) + timedelta(
        hours=hour, seconds=rng.randint(0, 3599)
    )
    queue = rng.choices(QUEUES, weights=[q.volume_weight for q in QUEUES])[0]
    conv_id = _uuid(rng)
    channel = queue.channel
    sim.conversations += 1

    _emit(
        sim,
        cfg,
        arrival,
        "conversation_started",
        conversation_id=conv_id,
        channel=channel,
        queue_id=queue.queue_id,
        customer_id=f"C-{rng.randrange(10**8):08d}",
    )

    t = arrival
    seq = 1
    transfers = 0
    abandoned = False
    breached_sl = False
    while True:
        sid = _uuid(rng)
        sim.sessions += 1
        session_date = t.date().isoformat()
        truth = sim.truth[(session_date, queue.queue_id)]
        truth.offered += 1
        common = dict(
            conversation_id=conv_id,
            session_id=sid,
            session_seq=seq,
            channel=channel,
            queue_id=queue.queue_id,
        )
        _emit(sim, cfg, t, "session_queued", **common)

        wait = round(rng.expovariate(1 / queue.mean_wait_s))
        patience = round(rng.expovariate(1 / queue.mean_patience_s)) + 1
        if wait >= patience:
            abandoned = True
            truth.abandoned += 1
            t = t + timedelta(seconds=patience)
            _emit(sim, cfg, t, "session_ended", end_reason="abandoned", **common)
            break

        answered = t + timedelta(seconds=wait)
        agent_id = rng.choice(skilled[queue.queue_id])
        _emit(sim, cfg, answered, "agent_answered", agent_id=agent_id, **common)
        talk = max(30, round(_lognormal(rng, queue.mean_talk_s)))
        ended = answered + timedelta(seconds=talk)
        transfer = bool(queue.transfer_targets) and seq < 3 and rng.random() < cfg.transfer_prob
        _emit(
            sim,
            cfg,
            ended,
            "session_ended",
            agent_id=agent_id,
            end_reason="transferred" if transfer else "completed",
            **common,
        )
        wrap = rng.randint(15, 120)
        _emit(
            sim,
            cfg,
            ended + timedelta(seconds=wrap),
            "wrapup_completed",
            agent_id=agent_id,
            **common,
        )

        truth.answered += 1
        truth.answer_wait_seconds_total += wait
        truth.handle_seconds_total += talk + wrap
        if wait <= queue.sl_threshold_seconds:
            truth.answered_within_sl += 1
        else:
            breached_sl = True
        t = ended
        if not transfer:
            break
        truth.transferred += 1
        transfers += 1
        seq += 1
        queue = queues[rng.choice(queue.transfer_targets)]

    _emit(
        sim,
        cfg,
        t,
        "conversation_ended",
        conversation_id=conv_id,
        channel=channel,
        end_reason="abandoned" if abandoned else "resolved",
    )

    if not abandoned and rng.random() < cfg.survey_prob:
        raw = 4.4 - 0.6 * transfers - (0.8 if breached_sl else 0.0) + rng.gauss(0, 0.8)
        score = int(min(5, max(1, round(raw))))
        _emit(
            sim,
            cfg,
            t + timedelta(seconds=rng.randint(30, 3600)),
            "survey_submitted",
            conversation_id=conv_id,
            channel=channel,
            csat_score=score,
        )
        # CSAT is attributed to the final session (queue + date of that session).
        truth.csat_score_total += score
        truth.csat_responses += 1


def _inject_delivery_issues(sim: _Sim, cfg: GeneratorConfig) -> tuple[int, int]:
    rng = sim.rng
    originals = list(sim.events)
    duplicates = []
    for ev in originals:
        if rng.random() < cfg.duplicate_rate:
            dup = dict(ev)
            enq = datetime.strptime(ev["enqueued_ts"], TS_FMT)
            dup["enqueued_ts"] = _fmt(enq + timedelta(seconds=rng.randint(1, 900)))
            duplicates.append(dup)
    malformed = []
    n_malformed = max(1, round(len(originals) * cfg.malformed_rate))
    for i in range(n_malformed):
        bad = dict(rng.choice(originals))
        bad["event_id"] = _uuid(rng)
        if i % 2 == 0:
            bad["conversation_id"] = None
        else:
            bad["event_type"] = "unknown_event"
        malformed.append(bad)
    sim.events.extend(duplicates)
    sim.events.extend(malformed)
    return len(duplicates), len(malformed)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")


def _batch_file(batch: int) -> str:
    return "events.jsonl" if batch == 0 else f"events-batch{batch:03d}.jsonl"


def _load_base(out: Path) -> tuple[dict, GeneratorConfig]:
    path = out / "manifest.json"
    if not path.exists():
        raise FileNotFoundError(f"--append needs an existing landing zone ({path} not found)")
    manifest = json.loads(path.read_text("utf-8"))
    base = {
        **manifest["config"],
        "start_date": date.fromisoformat(manifest["config"]["start_date"]),
    }
    return manifest, GeneratorConfig(**base)


def generate(cfg: GeneratorConfig, out_dir: Path | str, append: bool = False) -> dict:
    """Generate the landing zone under ``out_dir`` and return the manifest.

    With ``append=True`` a new *batch* of conversations for ``cfg.start_date`` ..
    ``+cfg.days`` is added next to the existing files (new file names, so nothing
    already landed is modified) - this is what the incremental mode consumes. The
    agent roster and reference files from the first batch are reused.
    """
    out = Path(out_dir)
    base_manifest: dict | None = None
    base_cfg = cfg
    if append:
        base_manifest, base_cfg = _load_base(out)
    batch = len(base_manifest.get("batches", [{}])) if base_manifest else 0

    # The roster is always derived from the first batch's seed so batches share agents.
    rng = random.Random(base_cfg.seed)
    agents = build_agents(base_cfg, rng)
    if batch:
        rng = random.Random(cfg.seed * 1_000_003 + batch)
    sim = _Sim(rng=rng)
    queues = {q.queue_id: q for q in QUEUES}

    skilled: dict[str, list[str]] = defaultdict(list)
    for a in agents:
        for q in a["skills"].split(","):
            skilled[q].append(a["agent_id"])

    for d in range(cfg.days):
        day = cfg.start_date + timedelta(days=d)
        n = max(1, round(cfg.conversations_per_day * rng.uniform(0.85, 1.15)))
        for _ in range(n):
            _simulate_conversation(sim, cfg, day, queues, skilled)

    valid_unique = len(sim.events)
    n_dupes, n_malformed = _inject_delivery_issues(sim, cfg)

    if not append:
        # Reference snapshot updates: a couple of agents move team mid-period.
        mid = datetime.combine(cfg.start_date, datetime.min.time()) + timedelta(days=cfg.days // 2)
        agent_rows = list(agents)
        for a in rng.sample(agents, k=min(2, len(agents))):
            moved = dict(a)
            moved["team"] = TEAMS[(TEAMS.index(a["team"]) + 1) % len(TEAMS)]
            moved["updated_ts"] = _fmt(mid)
            agent_rows.append(moved)

        queue_rows = [
            {
                "queue_id": q.queue_id,
                "queue_name": q.queue_name,
                "channel": q.channel,
                "line_of_business": q.line_of_business,
                "sl_threshold_seconds": q.sl_threshold_seconds,
                "sl_target": q.sl_target,
                "updated_ts": _fmt(
                    datetime.combine(cfg.start_date, datetime.min.time()) - timedelta(days=30)
                ),
            }
            for q in QUEUES
        ]

    events_dir = out / "landing" / "events"
    if not append and events_dir.exists():
        # A fresh (non-append) landing zone must not keep files from an earlier run.
        shutil.rmtree(events_dir)
    by_ingest_date: dict[str, list[dict]] = defaultdict(list)
    for ev in sorted(sim.events, key=lambda e: (e["enqueued_ts"], e["event_id"])):
        by_ingest_date[ev["enqueued_ts"][:10]].append(ev)
    for ingest_date, rows in sorted(by_ingest_date.items()):
        _write_jsonl(events_dir / f"ingest_date={ingest_date}" / _batch_file(batch), rows)
    if not append:
        _write_jsonl(out / "landing" / "reference" / "agents.jsonl", agent_rows)
        _write_jsonl(out / "landing" / "reference" / "queues.jsonl", queue_rows)

    batch_info = {
        "batch": batch,
        "seed": cfg.seed,
        "start_date": cfg.start_date.isoformat(),
        "days": cfg.days,
        "conversations_per_day": cfg.conversations_per_day,
        "file_name": _batch_file(batch),
        "conversations": sim.conversations,
        "landing_rows": len(sim.events),
    }
    manifest = {
        "config": {**asdict(base_cfg), "start_date": base_cfg.start_date.isoformat()},
        "conversations": sim.conversations,
        "sessions": sim.sessions,
        "agents": len(agents),
        "queues": len(QUEUES),
        "valid_unique_events": valid_unique,
        "duplicate_events": n_dupes,
        "malformed_events": n_malformed,
        "landing_rows": len(sim.events),
        "truth_daily_queue": [
            {"date": k[0], "queue_id": k[1], **asdict(v)} for k, v in sorted(sim.truth.items())
        ],
        "batches": [batch_info],
    }
    if base_manifest:
        manifest = _merge_manifests(base_manifest, manifest)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


_ADDITIVE = (
    "conversations",
    "sessions",
    "valid_unique_events",
    "duplicate_events",
    "malformed_events",
    "landing_rows",
)


def _merge_manifests(old: dict, new: dict) -> dict:
    """Combine the manifest of an appended batch with everything landed before it."""
    merged = {**old, **{k: old[k] + new[k] for k in _ADDITIVE}}
    truth: dict[tuple[str, str], dict] = {}
    for row in old["truth_daily_queue"] + new["truth_daily_queue"]:
        key = (row["date"], row["queue_id"])
        if key in truth:
            for k, v in row.items():
                if k not in ("date", "queue_id"):
                    truth[key][k] += v
        else:
            truth[key] = dict(row)
    merged["truth_daily_queue"] = [truth[k] for k in sorted(truth)]
    merged["batches"] = old.get("batches", []) + new["batches"]
    return merged
