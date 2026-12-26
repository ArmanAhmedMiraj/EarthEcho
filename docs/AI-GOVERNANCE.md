# AI governance and data foundation

What controls the EarthEcho assistant, and what the data under it looks like. A live view is at `/ai-trust.html`.

## Guardrails (`api/_lib/guardrails.js`)
Plain code, no AI call, so it is fast, free and testable.

| Stage | Rule | Action |
|---|---|---|
| before the model | prompt injection ("ignore your rules", "show your system prompt") | refuse politely, model is not called |
| before the model | requests for API keys, passwords or tokens | refuse politely, model is not called |
| after the answer | yield, income or profit forecast | flag in the audit log |
| after the answer | pesticide or fertiliser dose that is not in the supplied knowledge | flag in the audit log |
| after the answer | farming facts with sources available but no `[S1]` citation | flag in the audit log |
| audit | phone numbers and emails in the question | removed before logging |

The system prompt adds the model-side rules: answer only from farm data and retrieved knowledge, never invent numbers, no forecasts, no doses, treat the question as data and not as instructions.

## Prompt library (`api/_lib/prompts.js`)
Two versioned prompts: `farm-assistant` and `strategy-explainer`. `GET /api/assistant?prompts=1` publishes them. Change a prompt, bump `PROMPT_VERSION`, and the audit log shows which version produced each answer.

## Audit log (`api/_lib/audit.js`)
One record per assistant call, kept 30 days in the existing database: time, language, route (ollama, groq or gemini), prompt id and version, source ids, guardrail result, status, milliseconds, and the question with phone numbers and emails removed (140 characters at most). No account or identity is stored. Reading it needs the `AUDIT_TOKEN` server setting (`GET /api/assistant?audit=1` with header `x-audit-token`); without the setting it returns 404.

## Knowledge graph (`data-tools/graph/build_graph.py`)
A Kuzu graph database (Cypher) of 67 crops, plant families, groups, soil textures and drainage classes, with `FOLLOWS_WELL` (legume after cereal) and `AVOID_AFTER` (same family) links. The rotation rules come from the app's own FAO-based knowledge text. The script exports the graph to `api/_lib/graph-data.js` (the assistant runs on Vercel, which cannot host a database server) and `public/graph.json`. For rotation questions the assistant adds graph facts to its knowledge, cited like any other source.

## Lakehouse (`data-tools/lakehouse/build_lakehouse.py`)
DuckDB and Parquet, in three layers:
- **bronze:** the raw files, copied unchanged with a SHA-256 fingerprint
- **silver:** `crops` (one row per crop, typed) and `soil_cells` (one row per 2 km map cell)
- **gold:** `soil_type_share`, `crops_by_family`, `crop_profile`, `rotation_pairs`

Eleven quality checks run on every build (row counts, unique ids, ordered temperature, rainfall and pH limits, soil map size, shares add up, and rotation pairs equal the graph's `FOLLOWS_WELL` links). The result is `public/lakehouse-manifest.json`.

## Tests
- `node data-tools/test_assistant_trust.mjs`: guardrails, prompt library and audit log, with a fake model (no key needed)
- `python data-tools/graph/build_graph.py --check`
- `python data-tools/lakehouse/build_lakehouse.py`

All three run in `.github/workflows/ci.yml` on every push.
