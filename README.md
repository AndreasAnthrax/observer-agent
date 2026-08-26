# 🌍 OBSERVER

An OpenClaw agent that watches the world and writes a phone-readable morning brief. It runs on a cron, posts to Discord, and makes calibrated predictions that get scored against prediction markets.

> **I observe. I synthesize. I never act on what I see.**
> — `docs/IDENTITY.md`

Push-only by design. It does not answer chat — not even "anything happening today?"

---

## Contents

- [What this repo is](#what-this-repo-is)
- [Agent definition](#agent-definition)
- [LLMs wired to it](#llms-wired-to-it)
- [Engines](#engines)
- [Pipelines](#pipelines)
- [CLI reference](#cli-reference)
- [MCP servers](#mcp-servers)
- [Local infrastructure](#local-infrastructure)
- [Sources](#sources)
- [Forecast accountability](#forecast-accountability)
- [Modes](#modes)
- [Guardrails](#guardrails)
- [Repo layout](#repo-layout)
- [Known issues](#known-issues)

---

## What this repo is

A snapshot of a **live** agent running under [OpenClaw](https://github.com/openclaw) on Andy's machine. The agent's real home is `~/.openclaw/workspace/observer/`; this repo mirrors the code, config, prompts, and docs so they're versioned and reviewable.

Not included, deliberately: `state/observer-state.json` (89 KB of rolling dedupe hashes), the dev-era HTML smoke tests, the `work/` symlink into `~/Documents`, and anything under `~/.openclaw/agents/observer/` (session DBs and auth profiles — secrets).

---

## Agent definition

OBSERVER is a JSON entry in `~/.openclaw/openclaw.json` under `.agents.list[]`. Mirrored here as [`config/agent.json`](config/agent.json):

```json
{
  "id": "observer",
  "identity": { "name": "OBSERVER", "emoji": "🌍" },
  "model": {
    "primary": "openai/gpt-5.5",
    "fallbacks": ["polyllm/large_ctx", "polyllm/fast", "polyllm/reasoning"]
  },
  "models": {
    "openai/gpt-5.5": { "agentRuntime": { "id": "codex" } },
    "polyllm/reasoning": {}, "polyllm/fast": {}, "polyllm/large_ctx": {}
  }
}
```

It defines **no `workspace` and no `tools` override**, so it inherits `.agents.defaults`. Its behavior comes almost entirely from the workspace markdown (`docs/`) plus the cron payloads (`config/prompt-*.md`).

---

## LLMs wired to it

Two tiers, and they serve different jobs.

### Agent reasoning — the model that *is* OBSERVER

| Role | Model | Runtime | Notes |
|---|---|---|---|
| Primary | `openai/gpt-5.5` | **codex** agentRuntime | Runs the cron turns |
| Fallback 1 | `polyllm/large_ctx` | PolyLLM router | Observed in use 2026-08-21 |
| Fallback 2 | `polyllm/fast` | PolyLLM router | |
| Fallback 3 | `polyllm/reasoning` | PolyLLM router | |

### Extraction — the model inside the toolchain

`tools/extract_entities.py` does entity/claim extraction via Google **`langextract`**, routed through `tools/polyllm_provider.py` to a local PolyLLM daemon. Default model id is **`polyllm-fast`**.

Model-id grammar is `polyllm-<tier>`, with tier resolved by precedence: explicit arg → id suffix → `OBSERVER_EXTRACT_TIER` env → `"fast"`.

PolyLLM's tier chains (`~/Agent_Generator/mcp/polyllm/tiers.yaml`) are all **free-tier providers**:

| Tier | Chain |
|---|---|
| `fast` | groq → cerebras → gemini → nvidia → ollama_cloud → openrouter → mistral → github_models → zai → huggingface |
| `reasoning` | ollama_cloud → cerebras → groq → … |
| `large_ctx` | ollama_cloud → gemini → mistral → nvidia |

> There is **no NER library and no spaCy/transformers model anywhere.** "Entity extraction" is few-shot LLM extraction with character-offset grounding.

---

## Engines

| Engine | Endpoint / location | Purpose |
|---|---|---|
| **PolyLLM** | `http://127.0.0.1:8765/chat` | Multi-provider LLM router, free-tier chains, loopback, no auth |
| **SearXNG** | `http://127.0.0.1:8899` | Private metasearch (news). PM2 process `observer-searxng`, limiter off → no Redis |
| **EmbedAnything** | `~/.openclaw/osint/intel/.venv` | Local embeddings, `all-MiniLM-L6-v2` (384-dim) — semantic dedupe + `hunt` RAG |
| **Shadowbroker** | `http://127.0.0.1:8077` | Loopback command channel; serves ~1900 prediction-market events with consensus odds |
| **bouncy-stealth-mcp** | Rust binary + `cloakbrowser` sidecar | Authorized-only stealth browsing |
| **codex agentRuntime** | `~/.openclaw/agents/observer/agent/codex-home` | The runtime executing gpt-5.5 turns |

No Docker anywhere — native venvs + PM2.

---

## Pipelines

There are **three**, and they're independent. Note there is no orchestrator script: the agent model is the glue, shelling out to standalone CLIs.

### 1. Daily morning brief — `30 7 * * 1-5` America/New_York

Delivered to Discord `1509778108822065213` (#observer-wall). Timeout 300s. Full prompt: [`config/prompt-daily-brief.md`](config/prompt-daily-brief.md).

```
sources.yaml (allow-list)
      │  curl -sL --max-time 10       ← web tools are DISABLED; curl only
      ▼
last-24h filter
      ▼
SHA-256 dedupe (canonical URL + headline) vs observer-state.json, 7-day window
      ▼
rank: geopol + markets-adjacent first
      ▼
synthesize 5-section brief  ≤8 bullets · ≤300 words · no tables · no code blocks
      ▼
persist → state/last-brief.md + state/observer-state.json
      ▼
FINAL reply is ONLY the brief text — posted verbatim
```

Brief sections: **World** · **Markets-adjacent** · **Watchlist** · **Caveats** · **Worth Andy's attention?**
If a draft can't fit the contract, it cuts content — never formatting. Example: [`examples/last-brief.md`](examples/last-brief.md).

Failure mode is explicit: if `sources.yaml` is missing or empty, output exactly `🌍 OBSERVER FAILED <ts> — sources.yaml missing or empty.` and stop.

### 2. Polymarket forecast loop — `0 11 * * *` America/New_York

Delivered to Discord `1510838215060361258`. Timeout 600s. **Paper only — never places trades** (trading is MARKET's lane). Full prompt: [`config/prompt-forecast-loop.md`](config/prompt-forecast-loop.md).

```
observer_scribe.py candidates --limit 8     ← PRICE-BLIND on purpose
      │  (45s hard cap; timeout ⇒ treat as 0 candidates and continue)
      ▼
research ≤6 markets via osint_sources.py markets / searxng / shadowbroker
      ▼
observer_scribe.py forecast --slug --prob --sources --evidence --confidence
      │  refuses contaminated writes → that is a CORRECT outcome, do not retry
      ▼
brier_loop.py score --gamma-timeout 6 --budget-seconds 45 --max-checks 25
      ▼
observer_scribe.py validate   ← must end VALIDATE: OK, else STOP
      ▼
short brief: forecasts, refusals, market-vs-OBSERVER Brier, VALIDATE result
```

Candidates are served **without crowd prices deliberately** — an independent forecast is the whole point, and the prompt forbids looking up market prices for them.

### 3. OSINT extraction / visualization — on-invoke only

```
osint_sources.py  → SearXNG / Shadowbroker / USGS / OpenSky / pizzint
      ▼
extract_entities.py --url  → scrapling → html_to_text()
      │  langextract(PROMPTS[mode], examples, model_id="polyllm-fast")
      │      └─ polyllm_provider.infer() ──POST──> :8765/chat
      │  build_triples() / build_claims() + is_named_private_individual() guard
      ▼  {"title", "triples":[[s,r,o]], "_grounded":[…], "_meta":{…}}
entity_graph.py  → nx.DiGraph → spring_layout(seed=7) → mxGraph XML
      ▼
logic_visualizer/drawio_render.py → HTML

map_view.py → Leaflet 1.9.4 + Carto dark tiles → situational_map.html   [parallel]
```

Grounding is real: evidence spans are sliced from the source text via langextract `char_interval`, falling back to `text.find()`, and flagged `grounded:false` if neither works.

---

## CLI reference

### `tools/osint_sources.py`

JSON HTTP APIs only — no RSS in this module.

| Command | Source | Notes |
|---|---|---|
| `search "<query>"` | SearXNG `:8899` news | Local metasearch |
| `quakes [min_mag]` | USGS GeoJSON | No key needed |
| `jets` | OpenSky live states | Anonymous, heavily rate-limited |
| `pizzint` | pizzint.watch | DC-activity index + DEFCON. **Novelty / low confidence** |
| `markets` | Shadowbroker `:8077` | Polymarket + Kalshi consensus odds |

GDELT is deliberately dropped — unreachable from this box (returns `000`). Use `search` for that coverage.

### `tools/extract_entities.py`

```bash
python3 tools/extract_entities.py --url <url> [--mode <mode>] [--model polyllm-<tier>]
```

Scrapes, extracts triples/claims, emits JSON. Retries 3× on empty extraction. Stealth escalation is gated behind `OBSERVER_STEALTH_OK=1`.

### `tools/entity_graph.py`

Consumes `extract_entities.py` output → directed graph → draw.io XML → HTML.

### `tools/map_view.py`

`gather()` → `render()` → self-contained Leaflet page.

### `tools/forecast.py` — ⚠️ deprecated, see [Known issues](#known-issues)

```bash
python3 tools/forecast.py record --q "<question>" --p <0..1> --by <date> [--ev …] [--ts …]
python3 tools/forecast.py list
python3 tools/forecast.py resolve --id <id> --outcome <0|1>
python3 tools/forecast.py calibration
```

Stdlib-only JSONL ledger. Computes Brier score and 10-point calibration buckets. **It sends no prompt and calls no model** — the agent does the reasoning; this only enforces structure.

### Environment variables

| Var | Purpose |
|---|---|
| `OBSERVER_EXTRACT_TIER` | Default PolyLLM tier (`fast` if unset) |
| `OBSERVER_EXTRACT_MODEL` | Override extraction model id |
| `OBSERVER_STEALTH_OK` | Must be `1` to allow stealth-browser escalation |
| `GEMINI_API_KEY`, `LANGEXTRACT_API_KEY`, `OPENAI_API_KEY` | Loaded from `~/.openclaw/.env` |

---

## MCP servers

Eleven MCP servers are registered globally in `openclaw.json`. They carry **no per-agent scoping** (each entry has only `command`/`args`/`env`), so all are reachable; these are the ones OBSERVER's docs actually use:

| Server | Transport | Used for |
|---|---|---|
| **bouncy-stealth** | Rust binary + `cloakbrowser 0.3.28` Python sidecar (MIT) | `cloak_browse_open` (url[, cookies, localStorage]) → session_id + html, `cloak_browse_read`, `cloak_browse_close`. **Navigate + read only** — no click/fill/eval |
| **discord** | Python shim | Brief + forecast delivery |
| **radar** | `run-server.sh` | Market radar (shared with market-observer) |

`bouncy-stealth` can seed authenticated sessions from the macOS Keychain (`--read-keychain <svc>`). That's account-grade access, and `docs/SOUL.md` restricts it to targets explicitly authorized in the current request.

Also registered, not OBSERVER-facing: `docai`, `gbrain`, `harvest`, `joypilot`, `pinterest`, `switch-diag`, `switchy-decoder`, `sys-switchy`.

---

## Local infrastructure

Per `docs/TOOLS.md` — native venvs + PM2, no Docker.

| Component | Path | Process |
|---|---|---|
| SearXNG | `~/.openclaw/osint/searxng/` (uv venv, py3.11, `searxng==2026.5.29`) | PM2 `observer-searxng` |
| SearXNG settings | `~/.openclaw/osint/searxng-settings.yml` | formats: html+json |
| SearXNG launcher | `~/.openclaw/osint/start_searxng.sh` | |
| EmbedAnything | `~/.openclaw/osint/intel/.venv/bin/python` | Apache-2.0, fully local |
| bouncy-stealth | `~/.openclaw/mcp/bouncy-stealth-mcp/target/release/` | Rust release build |

---

## Sources

`sources.yaml` — 10 sources, "$0/mo Tier 1", three categories:

| Category | Sources |
|---|---|
| **geopol** | GDELT 2.1 doc API, Reuters World, AP, BBC World |
| **markets-adjacent** | Reuters Business, Bloomberg (via Google News), Fed press releases |
| **think-tanks** | CSIS, Brookings, Atlantic Council |

Edits are supposed to go through the `propose-fix` patch flow, not direct writes.

`watchlist.yaml` — `terms: []`, empty since creation.

> **Reality check:** 7 of 10 sources currently fail. See [Known issues](#known-issues).

---

## Forecast accountability

This is the most interesting part of the system, and it has real scar tissue.

On **2026-07-04** an audit found lookahead contamination: an OBSERVER row for *"Will Morocco win on 2026-07-04?"* was logged at 99% **four hours after the match**, against a 29-hour-old crowd price. Twelve post-resolution rows plus 81 stale-gap rows were inflating the OBSERVER verdict. On clean rows only, **the crowd beats OBSERVER.**

The fix moved accountability out of this workspace into `~/code/polymarket-bot/`:

- **`brier_ledger.jsonl`** is the real ledger — 1,073 rows, 152 tagged `forecast_source:"observer"`, spanning 2026-05-29 → 2026-08-25.
- **`_tainted()`** in `brier_loop.py` excludes rows that are `quarantined`, `post_resolution` (`forecasted_at > end_date`), or `stale_crowd_gap` (`forecasted_at - captured_at > 2h`).
- **`observer_scribe.py`** is now the only sanctioned writer. It captures full market state at write time (crowd price, bid/ask/spread, liquidity, status, event start, resolution deadline, UTC+ET timestamps) and refuses contaminated forecasts with:

  `O_CLOSED` · `O_RESOLVED` · `O_EVENT_STARTED` · `O_TIMESTAMP_AFTER_RESOLUTION` · `O_NO_MARKET_STATE` · `O_BAD_TIME_ORDER` · `O_DECISIVE_INFO_PUBLIC`

- **`brier_loop.py forecast`** is hard-deprecated. The cron prompt forbids running it or editing any ledger file directly.

A refusal is a **correct outcome** — the agent is instructed to report it, not retry it or work around it.

---

## Modes

| Mode | Risk | What it does |
|---|---|---|
| `operate` | cron-safe | The daily brief |
| `diagnose` | cron-safe | Read-only investigation |
| `propose-fix` | cron-safe | Emits a 4-file patch folder to `work/proposed/observer-fix-<slug>/`. No auto-apply, no self-edit |
| `hunt` | on-invoke | SearXNG + EmbedAnything + stealth OSINT |
| `map` | on-invoke | USGS/OpenSky/pizzint fusion. **Aggregate/abstract only — never targeting a named individual** |
| `predict` | on-invoke | Labeled forecasts. Never leak into the factual morning brief |

---

## Guardrails

- **Observe, never act.** No trades, no contacting sources.
- **Scope separation.** Not MARKET (Polymarket operator), not WATCHTOWER (system watchdog), not JARVIS (overseer), not SCOUT.
- **Private-individual filter.** `is_named_private_individual()` drops triples/claims about bare private names, with `tools/public_figures.txt` (41 names: heads of state/government, central bankers, plus recurrent figures) as the allowlist — matched on full name *and* surname.
- **Aggregate-only mapping.** Never targeting a named individual.
- **Stealth is opt-in.** Requires `OBSERVER_STEALTH_OK=1` and per-request authorization.
- **No self-edit.** Fixes are proposed as patches, never applied by the agent.
- **Prediction/fact separation.** `predict` output never enters the morning brief.
- **Format contract is hard.** ≤8 bullets, ≤300 words, no tables.

---

## Repo layout

```
.
├── config/
│   ├── agent.json                 # the OpenClaw agent definition
│   ├── bindings.json              # Discord channel binding
│   ├── cron-jobs.jsonl            # both scheduled jobs (from openclaw.sqlite)
│   ├── prompt-daily-brief.md      # cron payload — the brief pipeline, verbatim
│   └── prompt-forecast-loop.md    # cron payload — the forecast pipeline, verbatim
├── docs/
│   ├── IDENTITY.md                # mission, modes, scope boundaries
│   ├── SOUL.md                    # hard NOTs
│   ├── AGENTS.md                  # workspace rules
│   ├── TOOLS.md                   # local infra wiring
│   ├── USER.md                    # output contract
│   └── HEARTBEAT.md               # intentionally empty (skips heartbeat API calls)
├── examples/
│   ├── last-brief.md              # a real brief, 2026-08-25
│   └── forecasts.sample.jsonl     # legacy ledger sample
├── tools/
│   ├── osint_sources.py           # source connectors
│   ├── extract_entities.py        # scrape + LLM extraction + grounding
│   ├── entity_graph.py            # triples → graph → draw.io XML
│   ├── polyllm_provider.py        # langextract → PolyLLM router
│   ├── map_view.py                # Leaflet situational map
│   ├── forecast.py                # legacy Brier ledger CLI (deprecated)
│   ├── public_figures.txt         # 41-name allowlist
│   └── logic_visualizer/          # draw.io → HTML renderer
├── sources.yaml
└── watchlist.yaml
```

---

## Known issues

Found in a source audit on 2026-08-25. Listed worst-first.

### ✅ FIXED — `tools/forecast.py` lookahead guard

*Was:* the file never imported `datetime`. `--ts` was caller-supplied and defaulted to `""`, **all live records had `"ts": ""`**, nothing compared `ts` to `resolve_by`, and `resolve()` accepted any outcome for any id at any time. A forecast could be recorded *after* the event resolved and still count toward the Brier score — the same hole the polymarket-bot scribe was built to close.

*Now (v2):*
- `ts` is stamped from the system clock at write time and cannot be forged.
- Recording after `resolve_by` has passed is refused with **`O_PAST_DEADLINE`**.
- Explicit backfill requires `--backfill-reason`, else **`O_UNJUSTIFIED_BACKFILL`**; backfilled rows are marked permanently and never scored.
- `taint()` mirrors `_tainted()` in `brier_loop.py` — rows with no timestamp, backfilled, or `ts > resolve_by` are excluded from the Brier score and reported under `excluded_tainted`.
- `resolve()` refuses **`O_DUPLICATE_ID`** and **`O_ALREADY_RESOLVED`** instead of silently mutating every match.
- Ledger path overridable via `OBSERVER_FORECAST_LEDGER` for testing.

Effect on the existing ledger: `calibration` now reports `brier_score: null` with `excluded_tainted: {no_timestamp: 2}`, instead of the meaningless **0.103** it previously computed over untimestamped rows.

### ✅ FIXED — dead sources (was 6 of 10 failing)

`sources.yaml` v2. All 12 sources verified returning items on 2026-08-25:

| Action | Source | Reason |
|---|---|---|
| Removed | GDELT 2.1 | `curl rc 28` timeout at both 10s and 25s — unreachable from this box |
| Replaced | Reuters World / Business | `feeds.reuters.com` is a dead domain (`curl rc 6`, DNS) → Google News `site:reuters.com` |
| Replaced | AP News | `apnews.com/rss` 404s → Google News `site:apnews.com` |
| Replaced | Brookings | HTTP 200 but zero `<item>` on every variant → War on the Rocks |
| Fixed | CSIS | `/analysis/rss.xml` 404s → root `/rss.xml` |
| Added | Al Jazeera, Guardian World, ECB | Restore breadth lost with GDELT |
| Kept | BBC, Bloomberg-via-GNews, Fed, Atlantic Council | Verified healthy |

Correction to the original audit: it listed **Fed as "empty"** — it actually returns 20 items and always did. It also implied Google News RSS was degraded to 1 item; that was a miscount (single-line XML counted as one line, not one item). GNews returns ~100.

Every category now has more than one working source, so no single failure blanks a section.

### 🟡 Empty watchlist

`watchlist.yaml` has `terms: []` and always has. Every brief prints "Watchlist: none."

### 🟡 HTML injection in `map_view.py:101-107`

Marker labels come from remote OSINT feeds and are interpolated into an inline `<script>`. `json.dumps` escapes quotes but not `</script>`, so a hostile ~60-char label can break out of the script block. Same class of issue for layer names.

### 🟡 ID collision in `forecast.py:46`

`_next_id` = `f"f{len(rows)+1:04d}"`. Delete any line and the next record duplicates an existing id — and `resolve()` then mutates *all* matches (no `break`).

### 🟡 Stale documentation

- `extract_entities.py` header/docstrings claim the backend is OpenAI `gpt-4o-2024-11-20`. The actual default is `polyllm-fast`.
- `docs/IDENTITY.md` describes a 9-agent roster. There are currently 23.

### 🟡 Config drift

The second Discord channel (`1510838215060361258`, forecast loop) exists **only** in the cron delivery field — it is absent from `openclaw.json` bindings. Config advertises one channel; the agent posts to two.

### 🟢 Minor

- `logic_visualizer/scripts/visualizer.py` is dead upstream code (pandas/pyecharts/loguru, Chinese docstrings, stock K-line charts). Nothing imports it; `ATTRIBUTION.md` confirms only `render_drawio_to_html` was lifted.
- `extract_entities.py:134` takes the *last line of stdout* as a temp-file path — any stray print from the scraper breaks it.
- Unclosed file handles on `json.load(open(...))` in `entity_graph.py:80`, `extract_entities.py:469`. `entity_graph.py:84` does POSIX-only `__file__.rsplit("/", 1)`.
- Calibration bucket labels are off by one (`f"{b}-{b+9}%"` spans `b`–`b+9.99`). Cosmetic.

### ✅ Clean

No hardcoded secrets anywhere in the workspace — only env-var *names*, loaded from `~/.openclaw/.env`. Every `urllib`/`requests`/`subprocess` call has an explicit timeout (12–300s).
