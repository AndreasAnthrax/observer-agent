# TOOLS.md — OBSERVER v2 local infra (Phase 1)

Environment-specific wiring for the OSINT toolkit. No Docker anywhere — native venvs + PM2.

## SearXNG (private metasearch) — Phase 1 ✅
- **Endpoint:** `http://127.0.0.1:8899` (localhost only, limiter OFF → no Redis dependency)
- **JSON API:** `curl 'http://127.0.0.1:8899/search?q=<query>&format=json&categories=news'`
- **Install:** `~/.openclaw/osint/searxng/` (uv venv, python 3.11, `searxng==2026.5.29`)
- **Settings:** `~/.openclaw/osint/searxng-settings.yml` (formats: html+json, secret_key set)
- **Process:** PM2 `observer-searxng` → `pm2 restart observer-searxng` / `pm2 logs observer-searxng`
- **Launcher:** `~/.openclaw/osint/start_searxng.sh`

## EmbedAnything (local embeddings / RAG / dedupe) — Phase 1 ✅
- **venv:** `~/.openclaw/osint/intel/.venv/bin/python` (`embed_anything`, Apache-2.0, fully local)
- **Model:** `sentence-transformers/all-MiniLM-L6-v2` (384-dim; cached in HF cache on first use)
- **API:** `EmbeddingModel.from_pretrained_hf("sentence-transformers/all-MiniLM-L6-v2")` then `embed_query([...], embedder=model)`
- **Use:** semantic dedupe (cosine-threshold over vectors) + `hunt`-mode RAG. Dedupe logic is built on top — not a built-in.

## OSINT connectors — Phase 1 ✅
- **Module/CLI:** `python3 ~/.openclaw/workspace/observer/tools/osint_sources.py <cmd>`
  - `search "<query>"` → SearXNG news (JSON)
  - `quakes [min_mag]` → USGS earthquakes (no key)
  - `pizzint` → pizzint.watch DC-activity index + DEFCON (novelty/low-confidence signal)
  - `jets` → OpenSky live aircraft states (anonymous, heavily rate-limited)
- **GDELT:** unreachable from this box (returns `000`) — use `search` (SearXNG) for that coverage instead.

## Stealth browse MCP (`bouncy-stealth-mcp`) — Phase 1 (authorized use only)
- **Binary:** `~/.openclaw/mcp/bouncy-stealth-mcp/target/release/bouncy-stealth-mcp` (Rust + `cloakbrowser 0.3.28` Python sidecar, MIT)
- **MCP tools:** `cloak_browse_open` (url[, cookies, localStorage]) → session_id+html, `cloak_browse_read`, `cloak_browse_close`. Navigate + read only (no click/fill/eval).
- **Power:** can seed authenticated sessions from macOS Keychain (`--read-keychain <svc>`). Account-grade access — **only against targets authorized in the current request** (see SOUL.md hard NOTs).
- **Smoke:** `~/.openclaw/mcp/bouncy-stealth-mcp/target/release/bouncy-stealth-mcp --smoke <url>`

## Shadowbroker — multi-domain OSINT backbone (read-only) — Phase 2 ✅
- **Endpoint:** `http://127.0.0.1:8077` (loopback = NO auth needed; `OPENCLAW_ACCESS_TIER=restricted` → read-only)
- **Install:** `~/.openclaw/osint/shadowbroker/backend/` (uv venv py3.11, FastAPI, native — NO Docker). `.env` there sets restricted tier + mesh disabled.
- **Process:** PM2 `observer-shadowbroker` → `pm2 restart observer-shadowbroker` / `pm2 logs observer-shadowbroker`. Launcher `~/.openclaw/osint/start_shadowbroker.sh`.
- **Discovery:** `GET http://127.0.0.1:8077/api/ai/tools` (access_tier + ~31 read commands).
- **Query (connector):** `python3 ~/.openclaw/workspace/observer/tools/osint_sources.py sb <cmd>` — e.g. `sb get_summary`, `sb search_news`, `sb find_flights`.
- **Raw:** `curl -s -X POST :8077/api/ai/channel/command -d '{"cmd":"get_summary","args":{}}'`
- **Live layers:** flights (+private jets), ships/carriers, satellites, GDELT conflict zones, FIRMS fires, SIGINT, mesh nodes, weather alerts, trains, gps_jamming, threat_level.
- **Note:** privacy-core Rust `.so` is absent → mesh/wormhole privacy layer degraded (logged, non-fatal). OSINT data API unaffected. NEVER track named individuals (private_jets layer — aggregate only, per SOUL).

## Logic-chain visualizer — Phase 2 ✅
- **Render:** `~/.openclaw/workspace/observer/tools/logic_visualizer/drawio_render.py` (stdlib-only; lifted+de-bloated from RKiding/Awesome-finance-skills, Apache-2.0, see ATTRIBUTION.md).
- **Use:** agent generates Draw.io `<mxGraphModel>` XML → `echo '<xml>' | python3 drawio_render.py out.html "Title"` → self-rendering HTML (diagrams.net viewer).
- **Prompt guide:** `logic_visualizer/references/PROMPTS.md`.

## Entity / logic-chain graph — Phase 2 ✅
- **Builder:** `~/.openclaw/workspace/observer/tools/entity_graph.py` (needs networkx → run with `~/.openclaw/osint/intel/.venv/bin/python`).
- **Use:** agent extracts `(subject, relation, object)` triples (NER is the model's job — NOT city2graph) → `echo '{"title":"...","triples":[["A","rel","B"],...]}' | python3 entity_graph.py - out.html` → NetworkX layout → Draw.io XML → HTML.

## Markets signal (added 2026-05-29) ✅
- **Connector:** `python3 ~/.openclaw/workspace/observer/tools/osint_sources.py markets` → SB prediction markets (Polymarket+Kalshi, ~1900 events w/ consensus odds) + financial layers (stocks/oil) + market news via SearXNG.
- **SB toggles:** `FINANCIAL_ENABLED=true`, `PREDICTION_MARKETS_ENABLED=true` in `shadowbroker/backend/.env`. Prediction markets populate immediately; stocks/oil (yfinance) fill on a slower scheduled fetch.
- **Lane:** SIGNAL ONLY — feeds the brief's "Markets-adjacent" section + hunt/predict. Trading/positions stay MARKET's lane.
- Patterns available to lift from `~/.openclaw/osint/finance-skills/` (alphaear-news/sentiment/stock/signal-tracker) if deeper market analysis is wanted.

## Prediction ledger — Phase 3 ✅
- **Tool:** `python3 ~/.openclaw/workspace/observer/tools/forecast.py <record|list|resolve|calibration>` (stdlib only).
- **Ledger:** `~/.openclaw/workspace/observer/state/forecasts.jsonl`.
- **Flow:** `record --q "<q>" --p <0..1> --by <date> --ev "..."` → later `resolve <id> yes|no` → `calibration` (Brier score + per-bucket observed rate). The LLM forecasts; this tracks the record. (Kronos NOT used — finance-only.)

## Situational map — Phase 3 ✅
- **Tool:** `python3 ~/.openclaw/workspace/observer/tools/map_view.py <out.html>` → self-contained Leaflet (CDN) map, no build/Docker.
- **Pulls:** Shadowbroker geo-layers (tracked/military flights, ships, GDELT conflict, FIRMS fires) + USGS quakes. ~592 live entities in testing.
- Lightweight local alternative to the AGPL globe apps (worldmonitor/worldwideview) — we did NOT clone those.

## Grounded extraction (langextract via PolyLLM) — Phase 4 ✅ (added 2026-05-30)
- **Tool:** `~/.openclaw/osint/extract/.venv/bin/python ~/.openclaw/workspace/observer/tools/extract_entities.py <triples|claims> (--url URL | --in FILE | -) [--title ..] [--out-grounded PATH]`
- **What it does:** Google `langextract` (Apache-2.0) does schema-enforced, **source-grounded** extraction — every triple/claim carries the verbatim source span + char offsets (`char_start/char_end`); unlocatable spans are flagged `grounded:false`. Replaces freehand triple/claim authoring in map/hunt.
- **venv:** dedicated `~/.openclaw/osint/extract/.venv` (uv; `langextract[openai]==1.5.0`). Kept separate from the intel venv to protect EmbedAnything. Reinstall: `uv pip install --python ~/.openclaw/osint/extract/.venv/bin/python 'langextract[openai]'`.
- **Backend = PolyLLM HTTP shim** (free local provider pool — no paid key). Default model `polyllm-fast` (→ groq llama-3.3-70b). Custom provider in `tools/polyllm_provider.py` posts to `http://127.0.0.1:8765/chat`. **The shim must be running:** `~/Agent_Generator/mcp/polyllm/Scripts/start_http_shim.sh` (the tool preflights `/healthz` and fails fast if it's down). Tier override: `OBSERVER_EXTRACT_TIER` or `--model polyllm-<tier>`.
  - Swap backends anytime via `OBSERVER_EXTRACT_MODEL`: `gemini-2.5-flash` (needs `GEMINI_API_KEY`/`LANGEXTRACT_API_KEY`; langextract's best path) or `gpt-4o-2024-11-20` (needs a **funded** `OPENAI_API_KEY` — the one in `.env` returns 429 insufficient_quota). `fence_output=True, use_schema_constraints=False` always (controlled-generation schema is Gemini-only).
- **Full text, not snippets:** `--url` scrapes via `scrape_with_scrapling.py full` (stealthy headers) then a stdlib HTML→text strip, so extraction grounds against article bodies (SearXNG's 300-char snippets are too short). Stealth escalation (`--stealth`) is gated behind `OBSERVER_STEALTH_OK=1` — Andy's per-request OK only (keeps the SCOUT-only cloak engine out of the default path).
- **Outputs:** `triples` → `{title, triples:[[s,r,o],...], _grounded:[...], _meta}` (the `triples` array pipes straight into `entity_graph.py`; `_grounded` is the audit sidecar). `claims` → `{source_url, title, claims:[{claim,evidence,char_start,char_end,entities,claim_type}], _meta}` for hunt evidence packs.
- **Guardrail (SOUL aggregate-only):** post-extraction filter drops any relation/claim whose subject/object/entity looks like a bare named **private individual**; titled officials (President Macron), orgs (Kennedy Center, Goldman Sachs), and allowlisted public figures pass. Bare-name public figures pass via the **editable allowlist** `tools/public_figures.txt` (matches full name AND surname, so "Putin"/"Vladimir Putin"/"President Putin" all pass) — append heads of state / officials / CEOs there as needed; do NOT add private individuals. Anyone not allowlisted and matching a bare-name pattern still drops and is logged in `_meta.dropped` for manual re-add. Tune heuristics via `ORG_HINTS`/`ROLE_HINTS` in the tool.
- **Chains:** map → `extract_entities.py triples --url <url> | entity_graph.py - <out.html>`. hunt → `extract_entities.py claims --url <url>` over deduped/top-K sources → render each as `- <claim> ["<evidence>" — <source_url>]`.

## Phase status — ALL COMPLETE
- Phase 1 (Foundation): SearXNG ✅, EmbedAnything ✅, connectors ✅, stealth MCP ✅, OBSERVER v2 charter ✅
- Phase 2 (Core): Shadowbroker read-only self-host ✅, logic-chain viz ✅, entity graphs (NER+NetworkX) ✅
- Phase 3 (Advanced): prediction ledger + calibration ✅, situational map (Leaflet) ✅
- Phase 4 (Extraction): langextract grounded triples/claims via PolyLLM shim ✅

## docai — PDF/table-aware ingestion (read-only)

Standalone MCP (`~/.openclaw/mcp/docai/`, registered as `docai`). Turns a local PDF/image into
structured text + tables + reading order, so grounded extraction works on documents, not just web
text. Cheap→expensive ladder: `opendataloader` (born-digital PDFs, fast) → `surya` (OCR for scans/
images/math).

- **`doc_extract(path, goal="markdown")`** — feed the markdown (and table context) into the
  langextract grounded-extraction path; keep the named-private-individual guardrail in force.
- **`doc_tables(path)`** — pull tables for table-aware claims (e.g. forecast=X, source_table=Y).
- **`doc_health()`** — engine status. New server → needs an MCP reconnect.
