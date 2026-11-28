"""Build the README diagrams as hand-laid-out SVG (light + dark variants).

Run from the repo root:  python docs/diagrams/build_svgs.py
Numbers in the example diagrams come from `python -m cclakehouse all` (seed 42).
"""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).parent

SANS = (
    "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, "
    "sans-serif, 'Apple Color Emoji', 'Segoe UI Emoji'"
)
MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"

THEMES = {
    "light": {
        "bg": "#ffffff",
        "border": "#d0d7de",
        "fg": "#1f2328",
        "muted": "#59636e",
        "card": "#ffffff",
        "stroke": "#d0d7de",
        "arrow": "#59636e",
        "landing": ("#f0f3f6", "#6e7781"),
        "bronze": ("#fbeee2", "#b5651d"),
        "silver": ("#eef2f6", "#5b6b80"),
        "gold": ("#fff4cc", "#a6780a"),
        "serve": ("#e6f4ea", "#1a7f37"),
        "blue": ("#e7f0fd", "#0969da"),
        "red": ("#ffebe9", "#cf222e"),
        "chips": {
            "python": ("#ddf4ff", "#0969da"),
            "duckdb": ("#fff8c5", "#7d4e00"),
            "arrow": ("#fbefff", "#8250df"),
            "delta": ("#d8f6f6", "#0b6e78"),
            "spark": ("#fff1e5", "#bc4c00"),
            "pandas": ("#ffeff7", "#bf3989"),
            "powerbi": ("#dafbe1", "#1a7f37"),
        },
    },
    "dark": {
        "bg": "#0d1117",
        "border": "#30363d",
        "fg": "#e6edf3",
        "muted": "#9198a1",
        "card": "#0d1117",
        "stroke": "#3d444d",
        "arrow": "#9198a1",
        "landing": ("#161b22", "#8b949e"),
        "bronze": ("#2b1d11", "#e0915a"),
        "silver": ("#19212b", "#a5b6cc"),
        "gold": ("#2a2310", "#e3b341"),
        "serve": ("#0f2419", "#3fb950"),
        "blue": ("#0c2140", "#58a6ff"),
        "red": ("#3a1418", "#ff7b72"),
        "chips": {
            "python": ("#0c2d6b", "#79c0ff"),
            "duckdb": ("#3b2f00", "#e3b341"),
            "arrow": ("#2b1a4a", "#d2a8ff"),
            "delta": ("#0b3036", "#56d4dd"),
            "spark": ("#3d1d00", "#ffa657"),
            "pandas": ("#3a0f2a", "#ff9bce"),
            "powerbi": ("#0f2d18", "#56d364"),
        },
    },
}

# Engine / library chips: key -> (label, palette, width in px).
CHIPS = {
    "python": ("Python", "python", 66),
    "duckdb": ("DuckDB", "duckdb", 70),
    "arrow": ("Arrow", "arrow", 58),
    "deltars": ("delta-rs", "delta", 74),
    "spark": ("Spark", "spark", 58),
    "sparksql": ("Spark SQL", "spark", 86),
    "deltaspark": ("delta-spark", "delta", 96),
    "pandas": ("pandas", "pandas", 66),
    "powerbi": ("Power BI", "powerbi", 80),
}
LEGEND = ["python", "duckdb", "arrow", "deltars", "spark", "deltaspark", "pandas", "powerbi"]


def _est(s: str, mono: bool, size: int = 13) -> float:
    """Generous text-width estimate, used only to space chips and text."""
    per = size * (0.6 if mono else 0.53)
    return sum(per * 1.4 if ord(ch) > 0x2000 else per for ch in s)


class Svg:
    def __init__(self, w: int, h: int, t: dict, title: str):
        self.w, self.h, self.t = w, h, t
        self.parts: list[str] = []
        self.title = title

    def add(self, s: str) -> None:
        self.parts.append(s)

    def rect(self, x, y, w, h, fill, stroke=None, rx=10, sw=1.5, dash=None):
        st = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}"{st}{da}/>'
        )

    def text(self, x, y, s, size=14, weight=400, fill=None, anchor="start", mono=False):
        fam = MONO if mono else SANS
        self.add(
            f'<text x="{x}" y="{y}" font-family="{escape(fam, {chr(39): "&apos;"})}" '
            f'font-size="{size}" font-weight="{weight}" fill="{fill or self.t["fg"]}" '
            f'text-anchor="{anchor}" xml:space="preserve">{escape(s)}</text>'
        )

    def lines(self, x, y, items, size=14, lh=20, anchor="start", fill=None):
        """items: str (sans) or (str, dict(mono/weight/fill))."""
        for i, it in enumerate(items):
            s, kw = (it, {}) if isinstance(it, str) else it
            self.text(
                x,
                y + i * lh,
                s,
                size=kw.get("size", size),
                weight=kw.get("weight", 400),
                fill=kw.get("fill", fill),
                anchor=anchor,
                mono=kw.get("mono", False),
            )

    def arrow(self, x1, y1, x2, y2, color=None, label=None, lx=None, ly=None):
        c = color or self.t["arrow"]
        self.add(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{c}" stroke-width="2" '
            f'marker-end="url(#ah)"/>'
        )
        if label:
            self.text(
                lx if lx is not None else (x1 + x2) / 2,
                ly if ly is not None else (y1 + y2) / 2 - 6,
                label,
                size=13,
                fill=self.t["muted"],
                anchor="middle",
            )

    def path_arrow(self, d, color=None):
        c = color or self.t["arrow"]
        self.add(f'<path d="{d}" fill="none" stroke="{c}" stroke-width="2" marker-end="url(#ah)"/>')

    def badge(self, cx, cy, n, color, r=13):
        self.add(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{color}"/>')
        self.text(cx, cy + 5, str(n), size=14, weight=700, fill=self.t["bg"], anchor="middle")

    def header(self, title, subtitle):
        self.text(24, 38, title, size=21, weight=700)
        self.text(24, 62, subtitle, size=14, fill=self.t["muted"])

    def chip(self, x, y, key) -> float:
        """Draw an engine chip with its text baseline at y; return the right edge."""
        label, pal, w = CHIPS[key]
        fill, accent = self.t["chips"][pal]
        self.rect(x, y - 15, w, 21, fill, accent, rx=10.5, sw=1.2)
        self.text(x + w / 2, y, label, size=13, weight=700, fill=accent, anchor="middle")
        return x + w

    @staticmethod
    def _item(it):
        """'@key' -> chip, ('mono', s) -> monospace, ('bold', s), plain str -> sans."""
        if isinstance(it, str) and it.startswith("@"):
            return "chip", it[1:], CHIPS[it[1:]][2]
        kind, s = ("sans", it) if isinstance(it, str) else it
        return kind, s, _est(s, kind == "mono")

    def chain_width(self, items, gap=6) -> float:
        return sum(self._item(it)[2] for it in items) + gap * (len(items) - 1)

    def chain(self, x, y, items, gap=6, fill=None, end=None) -> float:
        """Lay out chips and text left to right; right-align at `end` if given."""
        if end is not None:
            x = end - self.chain_width(items, gap)
        for it in items:
            kind, s, w = self._item(it)
            if kind == "chip":
                self.chip(x, y, s)
            else:
                self.text(
                    x,
                    y,
                    s,
                    size=13,
                    weight=700 if kind == "bold" else 400,
                    mono=kind == "mono",
                    fill=fill or (self.t["muted"] if s == "→" else None),
                )
            x += w + gap
        return x - gap

    def legend(self, x, y, caption="Who does the work:"):
        x = self.chain(x, y, [("bold", caption)], fill=self.t["muted"]) + 10
        for k in LEGEND:
            x = self.chip(x, y, k) + 8

    def render(self) -> str:
        t = self.t
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
            f'viewBox="0 0 {self.w} {self.h}" role="img" aria-label="{escape(self.title)}">\n'
            f"<title>{escape(self.title)}</title>\n"
            f'<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
            f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
            f'fill="{t["arrow"]}"/></marker></defs>\n'
            f'<rect x="0.75" y="0.75" width="{self.w - 1.5}" height="{self.h - 1.5}" rx="14" '
            f'fill="{t["bg"]}" stroke="{t["border"]}" stroke-width="1.5"/>\n'
            + "\n".join(self.parts)
            + "\n</svg>\n"
        )


def layer_card(s: Svg, x, y, w, h, key, title, body, size=14):
    band, accent = s.t[key]
    s.rect(x, y, w, h, band, accent, rx=12)
    s.add(f'<rect x="{x}" y="{y}" width="{w}" height="6" rx="3" fill="{accent}"/>')
    s.text(x + w / 2, y + 32, title, size=16, weight=700, anchor="middle")
    s.lines(x + w / 2, y + 58, body, size=size, anchor="middle")


# --------------------------------------------------------------------------- 1
def big_picture(t: dict) -> Svg:
    s = Svg(960, 616, t, "Big picture: contact-center events to trustworthy KPIs")
    s.header(
        "The big picture",
        "Messy contact-center events in  →  trustworthy daily KPIs out, proven by tests",
    )
    w, y, h = 160, 190, 210
    xs = [20, 210, 400, 590, 780]
    # "who does the work" lane above the cards
    s.text(24, 90, "WHO DOES THE WORK", size=13, weight=700, fill=t["muted"])
    ly, lh = 100, 70
    for bx, bw in [(20, 350), (400, 540)]:
        s.rect(bx, ly, bw, lh, t["card"], t["stroke"], rx=10, sw=1.2, dash="5 4")
    s.chain(36, ly + 28, ["@python", ("mono", "generator.py")])
    s.text(36, ly + 54, "random + json → JSONL files + manifest.json", size=13, fill=t["muted"])
    s.chain(416, ly + 28, [("bold", "💻 local (default)")])
    s.chain(
        560, ly + 28, ["@duckdb", ("mono", "SQL"), "→", "@deltars", ("mono", "write_deltalake")]
    )
    s.chain(416, ly + 54, [("bold", "☁ --engine spark")])
    s.chain(560, ly + 54, ["@sparksql", "→", "@deltaspark", ("mono", ".save(path)")])
    for cx in [100, 290, 480, 670, 860]:
        s.add(
            f'<line x1="{cx}" y1="{ly + lh}" x2="{cx}" y2="{y - 2}" stroke="{t["arrow"]}" '
            f'stroke-width="1.5" stroke-dasharray="3 3"/>'
        )
    cards = [
        (
            "blue",
            "📞 Calls & chats",
            [
                "Voice calls and chats",
                "6 queues · 30 agents",
                "transfers, hang-ups,",
                "surveys",
                ("synthetic, seeded", {"fill": t["muted"]}),
            ],
        ),
        (
            "landing",
            "📥 Raw events",
            [
                "JSON lines, one",
                "folder per day",
                ("⚠ duplicates", {"fill": t["red"][1]}),
                ("⚠ late arrivals", {"fill": t["red"][1]}),
                ("⚠ junk rows", {"fill": t["red"][1]}),
            ],
        ),
        (
            "bronze",
            "🥉 Bronze",
            [
                "Exact copy of",
                "every raw row",
                "+ which file",
                "+ when loaded",
                ("“what arrived”", {"fill": t["muted"]}),
            ],
        ),
        (
            "silver",
            "🥈 Silver",
            [
                "Typed and checked",
                "Duplicates removed",
                "Junk → quarantine",
                "Calls split into",
                "queue legs",
            ],
        ),
        (
            "gold",
            "🥇 Gold",
            [
                "Star schema:",
                "facts + dimensions",
                "kpi_daily per",
                "day × queue × channel",
                ("“what to report”", {"fill": t["muted"]}),
            ],
        ),
    ]
    for x, (k, title, body) in zip(xs, cards, strict=True):
        layer_card(s, x, y, w, h, k, title, body)
    for i in range(4):
        x1, x2 = xs[i] + w, xs[i + 1]
        s.arrow(x1 + 2, y + h / 2, x2 - 2, y + h / 2)
        s.badge((x1 + x2) / 2, y + h / 2 - 26, i + 1, t[cards[i + 1][0]][1])
    # row 2
    y2 = 458
    sb, sa = t["serve"]
    s.rect(210, y2, 540, 116, sb, sa, rx=12)
    s.text(232, y2 + 30, "✅ Parity tests", size=16, weight=700)
    s.lines(
        232,
        y2 + 54,
        [
            "Recompute every KPI three independent ways (from silver timestamps,",
            "the generator’s ground truth, BI-style roll-ups). Any mismatch fails CI.",
        ],
        size=14,
    )
    s.chain(
        232,
        y2 + 100,
        ["@deltars", ("mono", "to_pandas()"), "→", "@pandas", ("mono", "reference.py")],
    )
    bb, ba = t["blue"]
    s.rect(780, y2, 160, 116, bb, ba, rx=12)
    s.text(860, y2 + 30, "📊 Power BI", size=16, weight=700, anchor="middle")
    s.lines(860, y2 + 54, ["AHT · ASA · SL", "abandon · CSAT"], size=14, anchor="middle")
    s.text(860, y2 + 100, "export/*.parquet", size=13, mono=True, anchor="middle")
    gx = 860
    s.arrow(gx, y + h + 2, gx, y2 - 2)
    s.badge(gx + 22, (y + h + y2) / 2, 5, t["serve"][1])
    s.path_arrow(f"M {xs[4] + 30} {y + h + 2} L {xs[4] + 30} 428 L 480 428 L 480 {y2 - 3}")
    s.text(
        24,
        598,
        "Bronze = what arrived  ·  Silver = what really happened  ·  Gold = what we report.  "
        "Numbered circles = the 5 pipeline steps below.",
        size=13,
        fill=t["muted"],
    )
    return s


# --------------------------------------------------------------------------- 2
def five_steps(t: dict) -> Svg:
    rows = [
        (
            "blue",
            "Generate",
            ("generator.py", {"mono": True, "size": 13}),
            ["Seed 42 · 14 days", "400 conversations/day", "30 agents · 6 queues"],
            [
                "Simulates each call or chat:",
                "queue → answer → talk →",
                "transfer or hang up → wrap-up.",
                "Adds duplicates, late and",
                "malformed events on purpose.",
            ],
            [
                ("landing/events/", {"mono": True, "size": 13}),
                ("  ingest_date=*/", {"mono": True, "size": 13}),
                "agents + queues JSONL",
                ("manifest.json", {"mono": True, "size": 13}),
                "  = the true answers",
            ],
        ),
        (
            "bronze",
            "Ingest → Bronze",
            ("ingest_bronze()", {"mono": True, "size": 13}),
            ["All landing files (full),", "or only new ones (incr.)"],
            [
                "Copy each row as it is.",
                "Keep values as text.",
                "Add _source_file and",
                "_loaded_at (lineage).",
                "No business rules.",
            ],
            [
                ("bronze_events", {"mono": True, "size": 13}),
                ("bronze_agents", {"mono": True, "size": 13}),
                ("bronze_queues", {"mono": True, "size": 13}),
                ("37,618 event rows", {"fill": t["muted"]}),
            ],
        ),
        (
            "silver",
            "Clean → Silver",
            ("sql/silver/*.sql", {"mono": True, "size": 13}),
            [("bronze_* tables", {"mono": True, "size": 13})],
            [
                "Cast types and validate.",
                "Bad rows → quarantine.",
                "Same event_id twice → keep",
                "the earliest delivery.",
                "Build sessions + conversations.",
            ],
            [
                ("silver_events  37,168", {"mono": True, "size": 13}),
                ("silver_quarantine  74", {"mono": True, "size": 13}),
                ("silver_sessions  6,224", {"mono": True, "size": 13}),
                ("silver_conversations", {"mono": True, "size": 13}),
                ("  5,608 (+ agents, queues)", {"size": 13}),
            ],
        ),
        (
            "gold",
            "Model → Gold",
            ("sql/gold/*.sql", {"mono": True, "size": 13}),
            [("silver_* tables", {"mono": True, "size": 13})],
            [
                "Star schema for reporting:",
                "facts with 0/1 flags and",
                "second counters, dimensions.",
                "kpi_daily keeps sums AND",
                "ratios per day×queue×channel.",
            ],
            [
                ("fact_session", {"mono": True, "size": 13}),
                ("fact_conversation", {"mono": True, "size": 13}),
                ("dim_agent/queue/date", {"mono": True, "size": 13}),
                ("kpi_daily  84 rows", {"mono": True, "size": 13}),
            ],
        ),
        (
            "serve",
            "Check & serve",
            ("validate · kpis · export", {"mono": True, "size": 13}),
            ["Gold + silver tables", ("manifest.json", {"mono": True, "size": 13})],
            [
                "Recompute every KPI",
                "independently and compare.",
                "Mismatch → exit 1, CI red.",
                "Print the KPI summary.",
                "Export Parquet for BI.",
            ],
            [
                "✅ 0 mismatches",
                "KPI summary table",
                ("export/*.parquet", {"mono": True, "size": 13}),
                "→ 📊 Power BI",
            ],
        ),
    ]
    L, S = ("bold", "💻 local"), ("bold", "☁ spark")
    sql_local = [
        L,
        "@deltars",
        ("mono", "to_pyarrow_table()"),
        "→",
        "@duckdb",
        ("mono", "SQL on views"),
        "→",
        "@deltars",
        ("mono", "write_deltalake"),
    ]
    sql_spark = [
        S,
        "@deltaspark",
        ("mono", "read → temp view"),
        "→",
        "@sparksql",
        ("mono", "spark.sql(step)"),
        "→",
        "@deltaspark",
        ("mono", ".save(path)"),
    ]
    who = [
        [
            ["@python", ("mono", "random → json.dumps → *.jsonl, manifest.json")],
            [("sans", "Plain Python, the same for both engines")],
        ],
        [
            [
                L,
                "@duckdb",
                ("mono", "read_json"),
                "→",
                "@arrow",
                "→",
                "@deltars",
                ("mono", "write_deltalake(mode=overwrite)"),
            ],
            [
                S,
                "@spark",
                ("mono", "read.json"),
                "→",
                "@deltaspark",
                ("mono", "mode(overwrite).save(path)"),
            ],  # noqa: E501
        ],
        [sql_local, sql_spark],
        [sql_local, sql_spark],
        [
            [
                "@deltars",
                ("mono", "to_pandas()"),
                "→",
                "@pandas",
                ("mono", "reference.py compare + rollup"),
                "→",
                ("mono", "export/*.parquet"),
                "→",
                "@powerbi",
            ],
            [
                (
                    "sans",
                    "Same for both engines: Spark-written Delta tables are read back with delta-rs",
                )
            ],  # noqa: E501
        ],
    ]
    rh, gap, top = 200, 14, 146
    s = Svg(960, top + len(rows) * (rh + gap) + 40, t, "The pipeline in five steps")
    s.header(
        "The pipeline in 5 steps",
        "One command runs them all:  python -m cclakehouse all   (counts below: seed 42, defaults)",
    )
    s.legend(24, 98)
    cx = [(20, 200), (236, 196), (452, 266), (738, 190)]
    for col, (x, _w) in zip(["STEP", "GOES IN", "WHAT HAPPENS", "COMES OUT"], cx, strict=True):
        s.text(x + 8, top - 14, col, size=13, weight=700, fill=t["muted"])
    for i, (k, name, code, ins, what, outs) in enumerate(rows):
        y = top + i * (rh + gap)
        band, accent = t[k]
        s.rect(20, y, 920, rh, band, accent, rx=12)
        s.add(f'<rect x="20" y="{y}" width="7" height="{rh}" rx="3" fill="{accent}"/>')
        s.badge(52, y + 30, i + 1, accent, r=15)
        s.text(76, y + 36, name, size=17, weight=700)
        s.lines(40, y + 66, [code], size=13)
        for j, (items, (x, w)) in enumerate(zip([ins, what, outs], cx[1:], strict=True)):
            s.rect(x, y + 10, w, 114, t["card"], t["stroke"], rx=8, sw=1)
            s.lines(x + 12, y + 36, items, size=14, lh=19)
            if j < 2:
                nx = cx[j + 2][0]
                s.arrow(x + w + 2, y + 67, nx - 2, y + 67)
        s.rect(40, y + 134, 888, 56, t["card"], t["stroke"], rx=8, sw=1, dash="5 4")
        s.text(52, y + 154, "WHO", size=13, weight=700, fill=t["muted"])
        for li, line in enumerate(who[i]):
            if line[0] in (L, S):
                s.chain(92, y + 154 + li * 24, [line[0]])
                s.chain(182, y + 154 + li * 24, line[1:])
            else:
                s.chain(92, y + 154 + li * 24, line, fill=None)
    s.text(
        24,
        s.h - 16,
        "Shown: the default --mode full (every table overwritten). --mode incremental "
        "appends / MERGEs only new data (see Two modes).",
        size=13,
        fill=t["muted"],
    )
    return s


# --------------------------------------------------------------------------- 3
def one_call(t: dict) -> Svg:
    s = Svg(960, 1044, t, "Follow one phone call through the pipeline")
    s.header(
        "Follow one phone call through the pipeline",
        "Real rows from the seed-42 run (local engine) · conversation 5e8346d9… · times in UTC",
    )
    bb, ba = t["blue"]
    s.rect(20, 82, 920, 66, bb, ba, rx=12)
    s.lines(
        40,
        108,
        [
            "📞 A customer calls Tech Support, waits 18 s, talks to agent A-027 for 15 min and is transferred to Billing.",  # noqa: E501
            "Waits 16 s, agent A-013 resolves it, customer rates the call 3 / 5. One event was delivered twice.",  # noqa: E501
        ],
        size=14,
    )

    def band(y, h, key, title, note):
        b, a = t[key]
        s.rect(20, y, 920, h, b, a, rx=12)
        s.add(f'<rect x="20" y="{y}" width="7" height="{h}" rx="3" fill="{a}"/>')
        s.text(40, y + 28, title, size=16, weight=700)
        s.chain(0, y + 28, note, end=920)

    # bronze
    y = 166
    band(
        y,
        330,
        "bronze",
        "🥉 Bronze · bronze_events — 12 rows, copied exactly as delivered",
        ["@duckdb", ("mono", "read_json"), "→", "@deltars"],
    )
    hdr = f"{'event_ts':<9} {'event_type':<21} {'queue':<8} {'agent':<6} {'detail'}"
    rows = [
        ("09:15:10", "conversation_started", "Q-TEC-V", "", ""),
        ("09:15:10", "session_queued", "Q-TEC-V", "", "leg 1 starts waiting"),
        ("09:15:28", "agent_answered", "Q-TEC-V", "A-027", "waited 18 s"),
        ("09:30:28", "session_ended", "Q-TEC-V", "A-027", "end_reason = transferred"),
        ("09:30:28", "session_queued", "Q-BIL-V", "", "leg 2 starts waiting"),
        ("09:30:44", "agent_answered", "Q-BIL-V", "A-013", "waited 16 s"),
        ("09:31:24", "wrapup_completed", "Q-TEC-V", "A-027", ""),
        ("09:35:30", "session_ended", "Q-BIL-V", "A-013", "end_reason = completed"),
        ("09:35:30", "conversation_ended", "", "", "outcome = resolved"),
        ("09:36:00", "survey_submitted", "", "", "csat_score = 3"),
        ("09:36:45", "wrapup_completed", "Q-BIL-V", "A-013", "delivered 09:38:41"),
        ("09:36:45", "wrapup_completed", "Q-BIL-V", "A-013", "delivered 09:40:50  ← same event_id"),
    ]
    s.rect(40, y + 42, 880, 274, t["card"], t["stroke"], rx=8, sw=1)
    s.text(56, y + 64, hdr, size=13, weight=700, mono=True, fill=t["muted"])
    for i, (ts, et, q, a, d) in enumerate(rows):
        ry = y + 86 + i * 19
        dup = i == 11
        if dup:
            rb, ra = t["red"]
            s.rect(48, ry - 14, 864, 19, rb, None, rx=4)
        s.text(
            56,
            ry,
            f"{ts:<9} {et:<21} {q:<8} {a:<6} {d}",
            size=13,
            mono=True,
            fill=t["red"][1] if dup else None,
        )

    # silver
    y = 514
    band(
        y,
        232,
        "silver",
        "🥈 Silver — cleaned, de-duplicated, split into queue legs",
        ["@duckdb", ("mono", "SQL"), "→", "@deltars"],
    )
    s.rect(40, y + 42, 880, 34, t["card"], t["stroke"], rx=8, sw=1)
    s.text(
        56,
        y + 64,
        "silver_events: 11 rows — the duplicate wrap-up is dropped (earliest delivery, "
        "09:38:41, wins)",
        size=14,
    )
    s.rect(40, y + 86, 880, 90, t["card"], t["stroke"], rx=8, sw=1)
    s.text(56, y + 106, "silver_sessions  (one row per queue leg)", size=14, weight=700)
    sh = f"{'leg':<4}{'queue':<9}{'agent':<7}{'wait':>6}{'talk':>7}{'wrap':>6}{'handle':>8}  end_reason"  # noqa: E501
    s.text(56, y + 128, sh, size=13, weight=700, mono=True, fill=t["muted"])
    s.text(
        56,
        y + 147,
        f"{'1':<4}{'Q-TEC-V':<9}{'A-027':<7}{'18s':>6}{'900s':>7}{'56s':>6}{'956s':>8}  transferred",  # noqa: E501
        size=13,
        mono=True,
    )
    s.text(
        56,
        y + 166,
        f"{'2':<4}{'Q-BIL-V':<9}{'A-013':<7}{'16s':>6}{'286s':>7}{'75s':>6}{'361s':>8}  completed",
        size=13,
        mono=True,
    )
    s.rect(40, y + 186, 880, 34, t["card"], t["stroke"], rx=8, sw=1)
    s.text(
        56,
        y + 208,
        "silver_conversations: 1 row — 2 sessions · 1 transfer · outcome resolved · "
        "CSAT 3 (credited to the final leg)",
        size=14,
    )

    # gold
    y = 764
    band(
        y,
        182,
        "gold",
        "🥇 Gold — flags you can add up, then daily KPIs",
        ["@duckdb", ("mono", "SQL"), "→", "@deltars"],
    )
    s.rect(40, y + 42, 880, 62, t["card"], t["stroke"], rx=8, sw=1)
    gh = f"{'fact_session':<13}{'answered':>9}{'transferred':>12}{'within_SL':>10}{'final':>6}{'csat':>5}"  # noqa: E501
    s.text(56, y + 62, gh + "   SL rule", size=13, weight=700, mono=True, fill=t["muted"])
    s.text(
        56,
        y + 80,
        f"{'leg 1':<13}{'1':>9}{'1':>12}{'1':>10}{'0':>6}{'–':>5}   18 s ≤ 30 s (Tech)",
        size=13,
        mono=True,
    )
    s.text(
        56,
        y + 97,
        f"{'leg 2':<13}{'1':>9}{'0':>12}{'1':>10}{'1':>6}{'3':>5}   16 s ≤ 20 s (Billing)",
        size=13,
        mono=True,
    )
    s.rect(40, y + 112, 880, 58, t["card"], t["stroke"], rx=8, sw=1)
    s.text(
        56,
        y + 134,
        "kpi_daily  2026-01-07 · Q-BIL-V · voice:  offered 101 · answered 96 · "
        "AHT 434.7 s · SL 0.842",
        size=13,
        mono=True,
    )
    s.text(
        56,
        y + 156,
        "leg 2 is one of the 101 offered sessions; leg 1 counts in the Q-TEC-V row",
        size=14,
        fill=t["muted"],
    )

    # serve
    y = 964
    sb, sa = t["serve"]
    s.rect(20, y, 920, 60, sb, sa, rx=12)
    s.lines(
        40,
        y + 25,
        [
            "📊 A Power BI report on these tables shows Billing · Voice, 7 Jan: "
            "service level 84.2 %, AHT ≈ 7 min 15 s.",
            "✅ The parity tests (delta-rs → pandas) recompute these numbers from raw silver timestamps and manifest.json.",  # noqa: E501
        ],
        size=14,
    )
    return s


# --------------------------------------------------------------------------- 4
def engines(t: dict) -> Svg:
    s = Svg(960, 400, t, "Same SQL, two engines")
    s.header("Same SQL, two engines", "Pick with  --engine local  (default)  or  --engine spark")
    gb, ga = t["silver"]
    s.rect(20, 100, 200, 220, gb, ga, rx=12)
    s.text(120, 132, "📄 SQL files", size=16, weight=700, anchor="middle")
    s.lines(
        120,
        160,
        [
            ("sql/silver/*.sql", {"mono": True, "size": 13}),
            ("sql/gold/*.sql", {"mono": True, "size": 13}),
            "12 steps, run in",
            "pipeline.STEPS order",
        ],
        anchor="middle",
        lh=22,
    )
    s.text(120, 268, "+ bronze ingest", size=14, anchor="middle")
    s.text(120, 290, "(read JSON lines)", size=13, anchor="middle", fill=t["muted"])
    s.rect(250, 160, 170, 100, t["card"], t["stroke"], rx=10)
    s.text(335, 190, "translate()", size=15, weight=700, anchor="middle", mono=True)
    s.lines(
        335, 214, ["expands cc_* macros", "for the SQL dialect"], size=13, anchor="middle", lh=18
    )
    s.arrow(222, 210, 248, 210)
    bb, ba = t["blue"]
    s.rect(460, 86, 240, 116, bb, ba, rx=12)
    s.text(580, 114, "💻 LocalEngine", size=16, weight=700, anchor="middle")
    s.chain(480, 140, ["@duckdb", ("mono", "read_json"), "+ SQL"])
    s.chain(480, 166, ["@arrow", "→", "@deltars", "writes Delta"])
    s.text(580, 192, "No Java · laptop & CI", size=13, fill=t["muted"], anchor="middle")
    ob, oa = t["bronze"]
    s.rect(460, 222, 240, 116, ob, oa, rx=12)
    s.text(580, 250, "☁️ SparkEngine", size=16, weight=700, anchor="middle")
    s.chain(480, 276, ["@spark", ("mono", "read.json"), "+ Spark SQL"])
    s.chain(480, 302, ["@deltaspark", "writes Delta"])
    s.text(580, 328, "Fabric · Databricks · Synapse", size=13, fill=t["muted"], anchor="middle")
    s.path_arrow("M 422 200 L 440 200 L 440 144 L 457 144")
    s.path_arrow("M 422 220 L 440 220 L 440 280 L 457 280")
    s.text(440, 132, "local", size=13, fill=t["muted"], anchor="middle")
    s.text(440, 304, "spark", size=13, fill=t["muted"], anchor="middle")
    gdb, gda = t["gold"]
    s.rect(740, 120, 200, 180, gdb, gda, rx=12)
    s.text(840, 150, "🗂 Same Delta tables", size=15, weight=700, anchor="middle")
    s.lines(
        840,
        176,
        [
            ("lake/bronze/", {"mono": True, "size": 13}),
            ("lake/silver/", {"mono": True, "size": 13}),
            ("lake/gold/", {"mono": True, "size": 13}),
            "full: overwrite",
            "incr.: MERGE (local)",
            "✅ same validate",
        ],
        anchor="middle",
        lh=21,
    )
    s.path_arrow("M 702 144 L 720 144 L 720 190 L 737 190")
    s.path_arrow("M 702 280 L 720 280 L 720 230 L 737 230")
    s.text(
        24,
        380,
        "Re-read after each write: delta-rs → Arrow → DuckDB view (local), or spark.read → temp "
        "view (spark). validate: delta-rs → pandas.",
        size=13,
        fill=t["muted"],
    )
    return s


# --------------------------------------------------------------------------- 5
def step_row(s: Svg, x, y, n, color, title, chain_items, note=None):
    """Numbered step: badge, bold title, then a chip chain underneath."""
    s.badge(x + 14, y - 5, n, color)
    s.text(x + 36, y, title, size=14, weight=700)
    s.chain(x + 36, y + 26, chain_items)
    if note:
        s.text(x + 36, y + 48, note, size=13, fill=s.t["muted"])


def two_modes(t: dict) -> Svg:
    s = Svg(960, 640, t, "Two modes: full refresh vs incremental")
    s.header(
        "Two modes: full refresh vs incremental",
        "Same SQL, same tables, same KPIs.  Pick with  --mode full  (default)  or  "
        "--mode incremental",
    )
    # left: full refresh
    fb, fa = t["silver"]
    s.rect(20, 86, 450, 384, fb, fa, rx=12)
    s.add(f'<rect x="20" y="86" width="450" height="6" rx="3" fill="{fa}"/>')
    s.text(245, 120, "🔁 FULL REFRESH  (default)", size=16, weight=700, anchor="middle")
    s.text(
        245,
        142,
        "Rebuild everything from all landing files",
        size=13,
        anchor="middle",
        fill=t["muted"],
    )
    step_row(s, 36, 182, 1, fa, "Read ALL landing files", ["@duckdb", ("mono", "read_json")])
    step_row(
        s,
        36,
        252,
        2,
        fa,
        "Rebuild every table",
        ["@duckdb", "SQL", "→", "@deltars", ("mono", "overwrite")],
    )
    step_row(
        s,
        36,
        322,
        3,
        fa,
        "Rewrite all of kpi_daily",
        ["@duckdb", "|", "@sparksql", "→", ("mono", "overwrite")],
    )
    step_row(
        s,
        36,
        392,
        4,
        fa,
        "Save checkpoint (local engine)",
        ["@python", ("mono", "_checkpoints/incremental.json")],
        note="…so you can switch to incremental next time",
    )
    # right: incremental
    ib, ia = t["gold"]
    s.rect(490, 86, 450, 384, ib, ia, rx=12)
    s.add(f'<rect x="490" y="86" width="450" height="6" rx="3" fill="{ia}"/>')
    s.text(715, 120, "➕ INCREMENTAL", size=16, weight=700, anchor="middle")
    s.text(
        715,
        142,
        "Process only the files that are new since last time",
        size=13,
        anchor="middle",
        fill=t["muted"],
    )
    step_row(
        s,
        506,
        182,
        1,
        ia,
        "Find new files vs the checkpoint",
        ["@python", ("mono", "sha256"), "per landing file"],
    )
    step_row(
        s,
        506,
        246,
        2,
        ia,
        "Bronze: append only the new rows",
        ["@duckdb", "→", "@deltars", ("mono", "append")],
    )
    step_row(
        s,
        506,
        310,
        3,
        ia,
        "Silver + gold: MERGE touched conversations",
        ["@duckdb", "SQL", "→", "@deltars", ("mono", "merge")],
    )
    step_row(
        s,
        506,
        374,
        4,
        ia,
        "kpi_daily: replace only touched dates",
        ["@deltars", ("mono", "overwrite + predicate")],
    )
    s.badge(520, 433, 5, ia)
    s.text(542, 438, "Commit checkpoint LAST", size=14, weight=700)
    s.chip(718, 438, "python")
    s.text(792, 438, "atomic rename", size=13, fill=t["muted"])
    # when to use
    y = 494
    s.rect(20, y, 450, 104, t["card"], t["stroke"], rx=10)
    s.text(36, y + 26, "Use it when…", size=14, weight=700)
    s.lines(
        36,
        y + 50,
        [
            "• first run, demo, or SQL / business logic changed",
            "• you want to backfill everything",
            "• you run on Spark (incremental is local-engine only)",
        ],
        size=13,
        lh=19,
    )
    s.rect(490, y, 450, 104, t["card"], t["stroke"], rx=10)
    s.text(506, y + 26, "Use it when…", size=14, weight=700)
    s.lines(
        506,
        y + 50,
        [
            "• new files land every day / hour and history is big",
            "• you want work ∝ new data, not ∝ all data",
            "• proof: validate --compare-full → 0 differences",
        ],
        size=13,
        lh=19,
    )
    s.text(
        24,
        624,
        "Both modes write the same Delta tables, so you can switch any time. Safety nets fall "
        "back to a full rebuild automatically.",
        size=13,
        fill=t["muted"],
    )
    return s


# --------------------------------------------------------------------------- 6
def inc_lifecycle(t: dict) -> Svg:
    s = Svg(960, 662, t, "Incremental run: plan, process, commit checkpoint")
    s.header(
        "One incremental run, step by step",
        "plan_run() compares the landing zone with the checkpoint, then picks one of 3 actions",
    )
    lb, la = t["landing"]
    s.rect(20, 92, 260, 112, lb, la, rx=12)
    s.text(150, 120, "📂 landing/", size=15, weight=700, anchor="middle")
    s.lines(
        150,
        144,
        [
            ("events/ingest_date=*/*.jsonl", {"mono": True, "size": 13}),
            ("reference/*.jsonl", {"mono": True, "size": 13}),
            "append-only: files are never edited",
        ],
        anchor="middle",
        lh=20,
        size=13,
    )
    bb, ba = t["blue"]
    s.rect(680, 92, 260, 112, bb, ba, rx=12)
    s.text(810, 120, "📄 checkpoint", size=15, weight=700, anchor="middle")
    s.lines(
        810,
        144,
        [
            ("lake/_checkpoints/incremental.json", {"mono": True, "size": 12}),
            "sha256 of every processed file",
            "+ reference hashes, Delta versions",
        ],
        anchor="middle",
        lh=20,
        size=13,
    )
    s.rect(355, 104, 250, 88, t["card"], t["stroke"], rx=10)
    s.text(480, 134, "plan_run()", size=16, weight=700, anchor="middle", mono=True)
    s.chain(400, 164, ["@python", "hash + compare"])
    s.arrow(282, 148, 352, 148)
    s.arrow(678, 148, 608, 148)
    # three outcomes
    y0 = 252
    s.path_arrow(f"M 400 194 L 400 222 L 150 222 L 150 {y0 - 3}")
    s.path_arrow(f"M 480 194 L 480 {y0 - 3}")
    s.path_arrow(f"M 560 194 L 560 222 L 810 222 L 810 {y0 - 3}")
    sb, sa = t["silver"]
    s.rect(20, y0, 260, 180, sb, sa, rx=12)
    s.text(150, y0 + 28, "🟰 NOOP", size=16, weight=700, anchor="middle")
    s.lines(
        150,
        y0 + 56,
        ["no new files", "→ writes nothing", "(no Delta commits,", "checkpoint untouched)"],
        anchor="middle",
        size=13,
        lh=20,
    )
    rb, ra = t["red"]
    s.rect(350, y0, 260, 180, rb, ra, rx=12)
    s.text(480, y0 + 28, "🧱 BOOTSTRAP = full rebuild", size=15, weight=700, anchor="middle")
    s.lines(
        480,
        y0 + 54,
        [
            "• no checkpoint yet (first run)",
            "• checkpoint corrupt / unknown",
            "• lake tables missing",
            "• reference data changed",
            "• a landed file changed or vanished",
            "• you passed --reset",
        ],
        size=13,
        lh=21,
        anchor="middle",
    )
    gb, ga = t["gold"]
    s.rect(680, y0, 260, 180, gb, ga, rx=12)
    s.text(810, y0 + 28, "➕ INCREMENTAL", size=16, weight=700, anchor="middle")
    s.lines(
        810,
        y0 + 56,
        ["some files are new,", "everything else matches", "→ process only those", "files (below)"],
        anchor="middle",
        size=13,
        lh=20,
    )
    # steps band (incremental) + commit; bootstrap runs the full path, then commits
    y = 486
    s.path_arrow(f"M 720 {y0 + 182} L 720 {y - 3}")
    s.path_arrow(f"M 480 {y0 + 182} L 480 460 L 860 460 L 860 {y + 9}")
    s.text(600, 452, "full path, then ⑤", size=13, fill=t["muted"], anchor="middle")
    s.rect(20, y, 740, 120, t["card"], t["stroke"], rx=12)
    xs = [36, 210, 392, 574]
    rows = [
        (t["bronze"][1], "Bronze append", ["@deltars", ("mono", "append")]),
        (t["silver"][1], "Silver MERGE", ["@duckdb", "→", "@deltars"]),
        (t["gold"][1], "Gold MERGE", ["@duckdb", "→", "@deltars"]),
        (t["gold"][1], "kpi: touched dates", ["@deltars", ("mono", "predicate")]),
    ]
    for i, (x, (c, title, chain)) in enumerate(zip(xs, rows, strict=True)):
        s.badge(x + 14, y + 28, i + 1, c)
        s.text(x + 34, y + 33, title, size=14, weight=700)
        s.chain(x + 4, y + 64, chain)
        if i < 3:
            s.arrow(xs[i + 1] - 30, y + 28, xs[i + 1] - 4, y + 28)
    s.text(
        36,
        y + 100,
        "Safe to repeat: delete-then-append by source file · MERGE by key · replace by date",
        size=13,
        fill=t["muted"],
    )
    cb, ca = t["serve"]
    s.rect(780, y + 12, 160, 96, cb, ca, rx=10)
    s.badge(806, y + 40, 5, ca, r=12)
    s.text(826, y + 45, "Commit", size=15, weight=700)
    s.text(860, y + 68, "checkpoint", size=15, weight=700, anchor="middle")
    s.chain(794, y + 94, ["@python", "atomic"])
    s.arrow(762, y + 60, 777, y + 60)
    s.text(
        24,
        640,
        "⚡ Crash anywhere before ⑤ → old checkpoint still says those files are new → the next run "
        "simply repeats ①–④.",
        size=13,
        fill=t["muted"],
    )
    return s


# --------------------------------------------------------------------------- 7
def inc_batches(t: dict) -> Svg:
    s = Svg(960, 720, t, "Worked example: 3 batches and a no-op re-run")
    s.header(
        "Worked example: 3 batches + a re-run",
        "Real numbers from the CI sequence (seed 42, 300 conversations/day)",
    )
    cols = [
        (
            "Run 1 · bootstrap",
            t["red"],
            ["generate --days 5", "(Jan 5–9)"],
            "6 files (incl. late Jan 10)",
            "0 files  (no checkpoint)",
            ("bootstrap", "no checkpoint yet"),
            ["full rebuild", "bronze 10,379 rows", "1,551 conversations", "kpi_daily 30 rows"],
            "6 files · history 1",
        ),
        (
            "Run 2 · new days",
            t["gold"],
            ["generate --append", "--days 2  (Jan 10–11)"],
            "+3 files",
            "6 files",
            ("incremental", "3 new landing files"),
            ["bronze +4,032 rows", "MERGE 604 conversations", "kpi: replace 2 dates", "(12 rows)"],
            "9 files · history 2",
        ),
        (
            "Run 3 · late batch",
            t["gold"],
            ["generate --append", "--start-date 2026-01-06"],
            "+2 files (old date!)",
            "9 files",
            ("incremental", "2 new landing files"),
            ["bronze +340 rows", "MERGE 51 conversations", "kpi: replace Jan 6 only", "(6 rows)"],
            "11 files · history 3",
        ),
        (
            "Run 4 · re-run",
            t["silver"],
            ["(nothing new)"],
            "no new files",
            "11 files",
            ("noop", "no new landing files"),
            ["writes nothing", "Delta versions unchanged", "", ""],
            "11 files · unchanged",
        ),
    ]
    w, gap, x0 = 222, 10, 20
    rows_y = {"land": 88, "before": 214, "plan": 300, "work": 394, "after": 562}
    for i, (title, (bg, ac), land, landed, before, (act, why), work, after) in enumerate(cols):
        x = x0 + i * (w + gap)
        cx = x + w / 2
        s.rect(x, 88, w, 572, bg, ac, rx=12, sw=1.2)
        s.add(f'<rect x="{x}" y="88" width="{w}" height="6" rx="3" fill="{ac}"/>')
        s.badge(x + 22, 118, i + 1, ac)
        s.text(x + 42, 123, title, size=15, weight=700)
        s.lines(
            cx,
            152,
            [(ln, {"mono": True, "size": 12}) for ln in land],
            anchor="middle",
            lh=17,
        )
        s.text(cx, 194, landed, size=13, weight=700, anchor="middle")
        # before panel
        s.rect(x + 12, rows_y["before"], w - 24, 60, t["card"], t["blue"][1], rx=8, sw=1.2)
        s.text(
            cx,
            rows_y["before"] + 22,
            "📄 BEFORE",
            size=13,
            weight=700,
            anchor="middle",
            fill=t["blue"][1],
        )
        s.text(cx, rows_y["before"] + 44, before, size=13, anchor="middle")
        s.arrow(cx, rows_y["before"] + 62, cx, rows_y["plan"] - 4)
        # plan
        s.text(
            cx, rows_y["plan"] + 18, act.upper(), size=15, weight=700, anchor="middle", mono=True
        )
        s.text(cx, rows_y["plan"] + 40, why, size=13, anchor="middle", fill=t["muted"])
        s.arrow(cx, rows_y["plan"] + 52, cx, rows_y["work"] - 4)
        # work
        s.rect(x + 12, rows_y["work"], w - 24, 140, t["card"], t["stroke"], rx=8)
        chips = ["@duckdb", "@deltars"] if act != "noop" else ["@python"]
        s.chain(x + 24, rows_y["work"] + 26, chips)
        s.lines(cx, rows_y["work"] + 56, [ln for ln in work if ln], anchor="middle", size=13, lh=20)
        s.arrow(cx, rows_y["work"] + 142, cx, rows_y["after"] - 4)
        # after panel
        s.rect(x + 12, rows_y["after"], w - 24, 60, t["card"], t["serve"][1], rx=8, sw=1.5)
        s.text(
            cx,
            rows_y["after"] + 22,
            "📄 AFTER ✅",
            size=13,
            weight=700,
            anchor="middle",
            fill=t["serve"][1],
        )
        s.text(cx, rows_y["after"] + 44, after, size=13, anchor="middle")
    s.text(
        24,
        696,
        "Then  validate --compare-full  rebuilds a full-refresh lake from the same 11 files: "
        "12 tables, 0 differences.",
        size=13,
        fill=t["muted"],
    )
    return s


# --------------------------------------------------------------------------- 8
FAILURES = [
    # (title, crash_at or None, outcome kind, next run, test)
    (
        "Crash after bronze write",
        1,
        "retry",
        "files still new: drop their bronze rows, re-append",
        "crash_after_bronze_before_checkpoint",
    ),
    (
        "Crash in the middle of silver",
        2,
        "retry",
        "redo bronze (by file), MERGE again by key",
        "crash_mid_silver",
    ),
    (
        "Crash while saving checkpoint",
        5,
        "retry",
        "temp file + rename: old checkpoint kept, repeat",
        "crash_while_committing_checkpoint",
    ),
    (
        "Same file replayed, new name",
        None,
        "inc",
        "bronze keeps both copies, silver dedups event_id",
        "replayed_file_under_new_name",
    ),
    (
        "Same file re-delivered as-is",
        None,
        "noop",
        "same path + same sha256 → nothing to do",
        "redelivered_identical_file_is_skipped",
    ),
    (
        "Late events for an older date",
        None,
        "inc",
        "MERGE whole conversations, replace that date",
        "late_events_for_an_older_date",
    ),
    (
        "Nothing new landed",
        None,
        "noop",
        "no Delta commits, checkpoint unchanged",
        "noop_rerun_writes_nothing",
    ),
    (
        "Checkpoint corrupt / missing",
        None,
        "boot",
        "warn, ignore it, rebuild everything",
        "corrupt_checkpoint_falls_back_to_rebuild",
    ),
    (
        "Landed file edited or deleted",
        None,
        "boot",
        "history changed → rebuild everything",
        "modified_landed_file_triggers_rebuild",
    ),
    (
        "Reference data changed",
        None,
        "boot",
        "dims affect history → rebuild everything",
        "reference_change_triggers_rebuild",
    ),
]


def inc_failures(t: dict) -> Svg:
    rh = 62
    top = 132
    s = Svg(960, top + rh * len(FAILURES) + 56, t, "Failure and recovery matrix")
    s.header(
        "What can go wrong, and how the next run recovers",
        "Every row is a pytest in tests/test_incremental.py that ends with “lake == full refresh”",
    )
    kinds = {
        "retry": (t["blue"], "🔁 retry"),
        "inc": (t["gold"], "➕ incremental"),
        "noop": (t["silver"], "🟰 noop"),
        "boot": (t["red"], "🧱 bootstrap"),
    }
    s.text(36, 112, "Scenario", size=13, weight=700, fill=t["muted"])
    s.text(322, 112, "Steps ①–⑤  (✕ = crash point)", size=13, weight=700, fill=t["muted"])
    s.text(580, 112, "Next run", size=13, weight=700, fill=t["muted"])
    for i, (title, crash, kind, how, test) in enumerate(FAILURES):
        y = top + i * rh
        (kb, ka), klabel = kinds[kind]
        s.rect(20, y, 920, rh - 8, kb if i % 2 == 0 else t["card"], t["stroke"], rx=8, sw=1)
        s.text(36, y + 24, title, size=14, weight=700)
        s.text(36, y + 44, "test_" + test, size=11, mono=True, fill=t["muted"])
        # mini timeline
        for k in range(5):
            cx = 336 + k * 49
            done = crash is not None and k + 1 < crash
            hit = crash == k + 1
            if crash is None:
                fill, stroke = t["card"], t["stroke"]
            elif hit:
                fill, stroke = t["red"][0], t["red"][1]
            elif done:
                fill, stroke = t["serve"][0], t["serve"][1]
            else:
                fill, stroke = t["card"], t["stroke"]
            s.add(
                f'<circle cx="{cx}" cy="{y + 26}" r="13" fill="{fill}" stroke="{stroke}" '
                f'stroke-width="1.5"/>'
            )
            s.text(
                cx,
                y + 31,
                "✕" if hit else str(k + 1),
                size=13,
                weight=700,
                anchor="middle",
                fill=t["red"][1] if hit else (t["serve"][1] if done else t["muted"]),
            )
            if k < 4:
                s.add(
                    f'<line x1="{cx + 14}" y1="{y + 26}" x2="{cx + 35}" y2="{y + 26}" '
                    f'stroke="{t["stroke"]}" stroke-width="2"/>'
                )
        if crash is None:
            s.text(
                434, y + 50, "no crash: input changes", size=11, anchor="middle", fill=t["muted"]
            )
        s.rect(580, y + 8, 128, 24, kb, ka, rx=12, sw=1.2)
        s.text(644, y + 25, klabel, size=13, weight=700, anchor="middle", fill=ka)
        s.text(580, y + 48, how, size=13, fill=t["muted"])
    s.text(
        24,
        top + rh * len(FAILURES) + 30,
        "① bronze  ② silver  ③ gold  ④ kpi_daily  ⑤ checkpoint.  Green = done before the "
        "crash; the checkpoint is only written at ⑤.",
        size=13,
        fill=t["muted"],
    )
    return s


def main() -> None:
    builders = {
        "big-picture": big_picture,
        "pipeline-5-steps": five_steps,
        "one-call-walkthrough": one_call,
        "engines": engines,
        "two-modes": two_modes,
        "incremental-lifecycle": inc_lifecycle,
        "incremental-batches": inc_batches,
        "incremental-failures": inc_failures,
    }
    for name, fn in builders.items():
        for theme, t in THEMES.items():
            suffix = "" if theme == "light" else "-dark"
            (OUT / f"{name}{suffix}.svg").write_text(fn(t).render(), encoding="utf-8")
            print("wrote", f"{name}{suffix}.svg")


if __name__ == "__main__":
    main()
