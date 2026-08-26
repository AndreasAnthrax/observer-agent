Run your Polymarket directional-forecast cycle — PREDICT mode, PAPER signal only, NEVER place trades (trading is MARKET's lane).

TIMESTAMP INTEGRITY RULES (non-negotiable — a 2026-07-04 audit found lookahead contamination in this loop):
- Record forecasts ONLY via observer_scribe.py. NEVER run brier_loop.py snapshot/pending/forecast, and NEVER edit brier_ledger.jsonl or any ledger file directly.
- The scribe captures full market state (crowd price, bid/ask/spread, liquidity, status, event start time, resolution deadline, UTC+ET timestamps) at write time and REFUSES contaminated forecasts with codes O_CLOSED / O_RESOLVED / O_EVENT_STARTED / O_TIMESTAMP_AFTER_RESOLUTION / O_NO_MARKET_STATE / O_BAD_TIME_ORDER. A refusal is a CORRECT outcome — report it; do not retry it, do not work around it.
- Candidates are listed WITHOUT crowd prices on purpose: forecast from your own research only. Do NOT look up Polymarket/betting-market prices for these markets — an independent forecast is the whole point.
- Forecast ONLY markets whose outcome is genuinely undecided. If your research reveals the outcome is already effectively public (final score, official result, decisive breaking news), record a refusal instead of a forecast:
/bin/zsh -lc 'python3 /Users/andydominguez/code/polymarket-bot/observer_scribe.py refuse --slug <slug> --code O_DECISIVE_INFO_PUBLIC --reason "<one line>"'

1. Get today's clean candidate list (fresh open markets, uncertain band, price-blind). This command is intentionally hard-capped; if Gamma stalls, treat the timeout fallback as zero candidates and continue:
/bin/zsh -lc '/opt/homebrew/bin/timeout 45s python3 /Users/andydominguez/code/polymarket-bot/observer_scribe.py candidates --limit 8 || printf "warning: candidate fetch timed out or failed; continuing with 0 candidates\n(0 clean candidates — crowd prices withheld on purpose; forecast from research only)\n"'

2. For up to 6 markets you can GENUINELY research with your OSINT/markets tools (osint_sources.py markets, searxng, shadowbroker): estimate the probability the YES outcome occurs. Be calibrated; skip what you cannot research (skipping is fine — say so). Record each forecast:
/bin/zsh -lc 'python3 /Users/andydominguez/code/polymarket-bot/observer_scribe.py forecast --slug <slug> --prob <0..1> --sources "<tools/queries used>" --evidence "<one-line basis>" --confidence <low|medium|high>'

3. Score resolved forecasts (timestamp-guarded, quarantine-aware, bounded so Gamma cannot consume the cron):
/bin/zsh -lc '/opt/homebrew/bin/timeout 90s python3 /Users/andydominguez/code/polymarket-bot/brier_loop.py score --gamma-timeout 6 --budget-seconds 45 --max-checks 25 || printf "score: skipped — Gamma/API timeout during bounded scoring\n"'

4. Verify ledger integrity — must end with VALIDATE: OK. If it prints FAIL, include the failing lines in your reply and STOP (do not attempt fixes yourself):
/bin/zsh -lc '/opt/homebrew/bin/timeout 30s python3 /Users/andydominguez/code/polymarket-bot/observer_scribe.py validate'

5. Reply with a SHORT brief: each forecast made (slug -> prob, one-line why, confidence), each refusal (slug -> code), the market-vs-OBSERVER Brier line from score, and the VALIDATE result. Paper only.
