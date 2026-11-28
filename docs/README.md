# Docs

Start with the plain-language overview in the [README](../README.md).

| Document | What it covers |
|---|---|
| [architecture.md](architecture.md) | Reader/writer per hop, layer rules and the gold data model |
| [incremental.md](incremental.md) | Incremental mode: checkpoint, decision table, worked example over 3 batches, failure and recovery matrix, limitations |
| [pipeline_flows.md](pipeline_flows.md) | Sequence diagrams: end-to-end `all` run, re-runs, DuckDB vs Spark engine, incremental run |
| [event_model.md](event_model.md) | Synthetic event model, simulation rules and injected delivery problems |
| [../powerbi/semantic_model.md](../powerbi/semantic_model.md) | Power BI semantic model, relationships and connection options |
| [diagrams/](diagrams/) | README SVG diagrams (light + dark, built by `build_svgs.py`) and static PNG renders of the Mermaid diagrams |

![Architecture](diagrams/architecture.png)
