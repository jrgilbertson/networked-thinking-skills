- Replace manual `doctrine_version`, `rubric_version`, and `prompt_version`
  fields across the audit pipeline with a single lazy SHA-256 `contract_digest`
  bound into `model-judgment:v2:` cache keys, remove `[tool.networked-thinking]`
  from `pyproject.toml`, unify the four active audit JSON schemas on schema
  version `3.0.0` (preserving Markdown report format `1.0.0`), and retire the
  legacy deterministic audit engine (`audit_engine.py`, `audit_notes.py`),
  v1/v2 JSON schemas, `--audit-jsonl` compatibility paths, and static v1 golden
  fixtures (breaking audit JSON contract change).
