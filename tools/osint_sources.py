#!/usr/bin/env python3
"""OBSERVER v2 — OSINT source connectors (Phase 1).

Free / no-key sources + local SearXNG. Each function returns normalized dicts.
CLI: python3 osint_sources.py <search|quakes|pizzint|jets> [args]

No Docker. SearXNG runs locally on 127.0.0.1:8899 (limiter off).
GDELT intentionally omitted from the default path — unreachable from this box
(returns 000); add back via `search` (SearXNG news) instead.
"""
import json
import sys
import urllib.parse
import urllib.request

SEARXNG = "http://127.0.0.1:8899"
SHADOWBROKER = "http://127.0.0.1:8077"  # read-only OSINT backbone (loopback = no auth)
UA = "observer-osint/0.1 (+local)"


def _get(url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def searxng_search(query, categories="news", max_results=10):
    """Private metasearch via local SearXNG JSON API."""
    qs = urllib.parse.urlencode({"q": query, "format": "json", "categories": categories})
    data = _get(f"{SEARXNG}/search?{qs}", timeout=25)
    out = []
    for r in data.get("results", [])[:max_results]:
        out.append({
            "title": r.get("title"),
            "url": r.get("url"),
            "engine": r.get("engine"),
            "content": (r.get("content") or "")[:300],
            "published": r.get("publishedDate"),
        })
    return {"source": "searxng", "query": query, "count": len(out), "results": out}


def usgs_quakes(min_magnitude=4.5, period="day"):
    """USGS significant/large earthquakes. period: hour|day|week."""
    feed = f"https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/{min_magnitude_band(min_magnitude)}_{period}.geojson"
    data = _get(feed)
    out = []
    for f in data.get("features", []):
        p = f.get("properties", {})
        out.append({
            "place": p.get("place"),
            "magnitude": p.get("mag"),
            "time_ms": p.get("time"),
            "url": p.get("url"),
            "tsunami": p.get("tsunami"),
        })
    return {"source": "usgs", "feed": feed, "count": len(out), "events": out}


def min_magnitude_band(m):
    # USGS feeds are banded: 4.5, 2.5, 1.0, significant
    try:
        m = float(m)
    except (TypeError, ValueError):
        return "significant"
    if m >= 4.5:
        return "4.5"
    if m >= 2.5:
        return "2.5"
    if m >= 1.0:
        return "1.0"
    return "all"


def pizzint_index():
    """pizzint.watch DC-activity OSINT signal (novelty, low confidence)."""
    data = _get("https://www.pizzint.watch/api/dashboard-data")
    return {
        "source": "pizzint",
        "overall_index": data.get("overall_index"),
        "defcon_level": data.get("defcon_level"),
        "active_spikes": data.get("active_spikes"),
        "timestamp": data.get("timestamp"),
        "events": data.get("events", [])[:5],
    }


def opensky_states(lamin=None, lomin=None, lamax=None, lomax=None):
    """OpenSky live aircraft states (anonymous, heavily rate-limited)."""
    base = "https://opensky-network.org/api/states/all"
    if all(v is not None for v in (lamin, lomin, lamax, lomax)):
        base += f"?lamin={lamin}&lomin={lomin}&lamax={lamax}&lomax={lomax}"
    data = _get(base, timeout=15)
    states = data.get("states") or []
    out = [{"icao24": s[0], "callsign": (s[1] or "").strip(), "country": s[2],
            "lon": s[5], "lat": s[6], "baro_alt": s[7]} for s in states[:25]]
    return {"source": "opensky", "time": data.get("time"), "count": len(states), "sample": out}


def _post(url, payload, timeout=15):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def shadowbroker(cmd="get_summary", **args):
    """Query the local Shadowbroker read-only AI command channel.
    Common read cmds: get_summary, get_layer_slice, find_flights, find_ships,
    search_news, entities_near, brief_area, what_changed, correlate_entity."""
    res = _post(f"{SHADOWBROKER}/api/ai/channel/command", {"cmd": cmd, "args": args})
    return {"source": "shadowbroker", "cmd": cmd, "result": res.get("result", res)}


def markets():
    """Markets-adjacent SIGNAL (not trading — trading is MARKET's lane).
    Pulls Shadowbroker financial + prediction-market layers + market news via SearXNG.
    Requires SB FINANCIAL_ENABLED=true and PREDICTION_MARKETS_ENABLED=true."""
    out = {"source": "markets"}
    try:
        pm = _post(f"{SHADOWBROKER}/api/ai/channel/command",
                   {"cmd": "get_prediction_markets", "args": {"limit": 12}})
        out["prediction_markets"] = (pm.get("result") or {}).get("data", pm.get("result"))
    except Exception as e:  # noqa: BLE001
        out["prediction_markets_error"] = str(e)
    try:
        fin = _post(f"{SHADOWBROKER}/api/ai/channel/command",
                    {"cmd": "get_layer_slice", "args": {"layers": ["stocks", "oil"], "limit_per_layer": 15}})
        out["financial"] = (fin.get("result") or {}).get("data", {}).get("layers", {})
    except Exception as e:  # noqa: BLE001
        out["financial_error"] = str(e)
    try:
        out["news"] = searxng_search("markets oil gold dollar today", categories="news", max_results=6)["results"]
    except Exception as e:  # noqa: BLE001
        out["news_error"] = str(e)
    return out


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    cmd = sys.argv[1]
    try:
        if cmd == "search":
            q = sys.argv[2] if len(sys.argv) > 2 else "breaking world news"
            res = searxng_search(q)
        elif cmd == "quakes":
            res = usgs_quakes(min_magnitude=sys.argv[2] if len(sys.argv) > 2 else 4.5)
        elif cmd == "pizzint":
            res = pizzint_index()
        elif cmd == "jets":
            res = opensky_states()
        elif cmd == "sb":
            sb_cmd = sys.argv[2] if len(sys.argv) > 2 else "get_summary"
            res = shadowbroker(sb_cmd)
        elif cmd == "markets":
            res = markets()
        else:
            print(f"unknown command: {cmd}\n{__doc__}")
            sys.exit(2)
        print(json.dumps(res, indent=2, default=str))
    except Exception as e:  # noqa: BLE001 - CLI surface
        print(json.dumps({"error": str(e), "command": cmd}))
        sys.exit(1)


if __name__ == "__main__":
    main()
