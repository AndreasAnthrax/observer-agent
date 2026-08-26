OBSERVER operate-mode cron tick. Produce today's 7:30am ET world brief and post it.

Follow your SKILL.md Section 2 (operate) and Section 1.3 (brief template). Steps:

1. Read your allow-list: ~/.openclaw/workspace/observer/sources.yaml. If missing or empty, output exactly: 🌍 OBSERVER FAILED <ts> — sources.yaml missing or empty. and stop.
2. Read watchlist: ~/.openclaw/workspace/observer/watchlist.yaml (currently empty -> show "Watchlist: none").
3. Fetch each source with Bash curl (web tools are disabled, so use: curl -sL --max-time 10 <url>). RSS + GDELT 2.1 free tier only. Never scrape bot-blocked sites. Skip any source that times out and note it in Caveats.
4. Filter: keep items published in the last 24h; SHA-256 dedupe of (canonical URL + headline) against ~/.openclaw/workspace/observer/state/observer-state.json (last 7 days); rank geopol + markets-adjacent first.
5. Synthesize the 5-section phone-readable brief: <=8 bullets total, <=300 words, no tables, no code blocks, per the Section 1.3 template (World / Markets-adjacent / Watchlist / Caveats / Worth Andy's attention?).
6. Persist: write the brief to ~/.openclaw/workspace/observer/state/last-brief.md and update ~/.openclaw/workspace/observer/state/observer-state.json with new hashes + run timestamp.
7. Your FINAL reply must be ONLY the brief text (no preamble, no postscript) — it is posted verbatim to #observer-wall.

Hard rules: I observe, I synthesize, I never act. No trades. No contacting sources. RSS + free APIs only. Never exceed 8 bullets / 300 words.
