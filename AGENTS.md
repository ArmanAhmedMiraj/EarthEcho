# AGENTS.md

Conventions for any AI coding agent working in this repository.

- Stack: React 19 + Vite front end, MapLibre for maps, Vercel serverless functions in `api/` (Hobby plan: at most 12 functions, so shared code lives in `api/_lib/`).
- Language: every screen exists in English and Bengali (`src/i18n*.js`). Add both when you add text.
- Honesty rule: every number shows its source and whether it was entered, assumed or estimated. Never add a yield or income forecast.
- Assistant (`api/assistant.js`): answers only from FARM DATA and KNOWLEDGE, cites `[S1]` tags, keys stay in server environment variables.
- Knowledge base: `api/_lib/knowledge.js` (topics) and `api/_lib/ecocrop.js` (crop ranges). Search is BM25 in `api/_lib/retrieve.js`.
- MCP server: `mcp/earthecho-mcp.js` exposes the same knowledge base.
- Product spec and review gates: `docs/SPEC.md`.
- Checks before a commit: `npm run build`, and `python data-tools/test_farm_data.py` for the data tests.
- Small commits, one change each, written by the person committing.
- Agent: `agents/farm_advisor.py` (Pydantic AI) calls the MCP servers as tools; run it with `AGENT_MODEL=test` for a key-free dry run.
- Data explorer page: `public/explore.html` (Plotly, Chart.js, D3.js over `public/crops/ecocrop.json`).
- Trust layer: `api/_lib/guardrails.js` (input and output checks), `api/_lib/prompts.js` (versioned prompt library, change a prompt = bump `PROMPT_VERSION`), `api/_lib/audit.js` (30-day audit log, read with `AUDIT_TOKEN`). Check: `node data-tools/test_assistant_trust.mjs`. Overview: `docs/AI-GOVERNANCE.md`, live page `public/ai-trust.html`.
- Graph and lakehouse: `data-tools/graph/build_graph.py` (Kuzu graph, exports `api/_lib/graph-data.js` and `public/graph.json`), `data-tools/lakehouse/build_lakehouse.py` (DuckDB bronze, silver, gold). Re-run the graph script after changing `public/crops/ecocrop.json`.
- The Vercel Hobby plan allows 12 functions and `api/` already has 12 files, so new endpoints go inside `api/assistant.js` as query options.

