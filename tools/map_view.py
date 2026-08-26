#!/usr/bin/env python3
"""OBSERVER v2 — situational map view (Phase 3).

Pulls geolocated OSINT layers from the local Shadowbroker channel (+USGS) and
renders a self-contained Leaflet HTML map (CDN JS, no build, no Docker). This is
the lightweight local alternative to cloning the AGPL globe apps (worldmonitor /
worldwideview) the research flagged as REFERENCE-only.

CLI: python3 map_view.py [out.html]
"""
import json
import sys
import urllib.request

SB = "http://127.0.0.1:8077/api/ai/channel/command"
USGS = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_day.geojson"
UA = "observer-map/0.1"

# layer -> (color, cap)
LAYER_STYLE = {
    "tracked_flights": ("#1f77b4", 150), "flights": ("#1f77b4", 150),
    "military_flights": ("#d62728", 60), "ships": ("#2ca02c", 60),
    "gdelt": ("#ff7f0e", 200), "firms_fires": ("#e6550d", 200),
    "earthquakes": ("#9467bd", 100),
}


def _get(url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace"))


def _post(payload, timeout=15):
    req = urllib.request.Request(SB, data=json.dumps(payload).encode(),
                                 headers={"User-Agent": UA, "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace"))


def extract_points(obj, cap):
    """Normalize either lat/lng dicts or GeoJSON Features -> [{lat,lon,label}]."""
    pts = []
    items = obj
    if isinstance(obj, dict):
        items = obj.get("features") or obj.get("results") or obj.get("items") or []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        lat = lon = None
        label = ""
        if it.get("type") == "Feature" or "geometry" in it:  # GeoJSON
            geom = it.get("geometry") or {}
            c = geom.get("coordinates") or []
            if len(c) >= 2:
                lon, lat = c[0], c[1]
            p = it.get("properties") or {}
            label = p.get("name") or p.get("place") or p.get("title") or ""
        else:  # flat dict
            lat = it.get("lat")
            lon = it.get("lng", it.get("lon"))
            label = (it.get("callsign") or it.get("name") or it.get("owner")
                     or it.get("registration") or "")
        if lat is None or lon is None:
            continue
        try:
            pts.append({"lat": float(lat), "lon": float(lon), "label": str(label)[:60]})
        except (TypeError, ValueError):
            continue
        if len(pts) >= cap:
            break
    return pts


def gather():
    layers = {}
    # Shadowbroker multi-layer slice
    try:
        want = ["tracked_flights", "military_flights", "ships", "gdelt", "firms_fires"]
        res = _post({"cmd": "get_layer_slice", "args": {"layers": want, "limit_per_layer": 200}})
        data = (res.get("result") or {}).get("data") or {}
        for name, payload in (data.get("layers") or {}).items():
            color, cap = LAYER_STYLE.get(name, ("#888888", 150))
            pts = extract_points(payload, cap)
            if pts:
                layers[name] = {"color": color, "points": pts}
    except Exception as e:  # noqa: BLE001
        layers["_sb_error"] = {"color": "#000", "points": [], "error": str(e)}
    # USGS quakes (independent, reliable)
    try:
        color, cap = LAYER_STYLE["earthquakes"]
        layers["earthquakes"] = {"color": color, "points": extract_points(_get(USGS), cap)}
    except Exception:  # noqa: BLE001
        pass
    return layers


def render(layers, out):
    groups_js, overlays = [], []
    for i, (name, ld) in enumerate(layers.items()):
        if name.startswith("_"):
            continue
        markers = ",".join(
            f'L.circleMarker([{p["lat"]:.4f},{p["lon"]:.4f}],{{radius:4,color:"{ld["color"]}",'
            f'fillOpacity:0.6,weight:1}}).bindPopup({json.dumps(p["label"] or name)})'
            for p in ld["points"]
        )
        groups_js.append(f'var g{i}=L.layerGroup([{markers}]);')
        overlays.append(f'{json.dumps(name+" ("+str(len(ld["points"]))+")")}:g{i}')
    total = sum(len(l["points"]) for l in layers.values() if not l.get("error"))
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>OBSERVER situational map</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>html,body,#map{{height:100%;margin:0}}#t{{position:absolute;z-index:1000;top:8px;left:50px;background:#fff;padding:4px 8px;font:13px sans-serif;border:1px solid #ccc}}</style>
</head><body><div id="t">🌍 OBSERVER situational map — {total} entities</div><div id="map"></div>
<script>
var map=L.map('map').setView([20,0],2);
L.tileLayer('https://{{s}}.basemaps.cartocdn.com/dark_all/{{z}}/{{x}}/{{y}}.png',{{attribution:'© OSM/Carto'}}).addTo(map);
{''.join(groups_js)}
var overlays={{{','.join(overlays)}}};
Object.values(overlays).forEach(function(g){{g.addTo(map);}});
L.control.layers(null,overlays,{{collapsed:false}}).addTo(map);
</script></body></html>"""
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    return out, total, {k: len(v["points"]) for k, v in layers.items() if not v.get("error")}


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "situational_map.html"
    layers = gather()
    path, total, counts = render(layers, out)
    print(json.dumps({"html": path, "total_points": total, "layers": counts}))


if __name__ == "__main__":
    main()
