#!/usr/bin/env python3
"""OBSERVER v2 — logic-chain visualizer (clean stdlib-only render).

Lifted + de-bloated from RKiding/Awesome-finance-skills alphaear-logic-visualizer
(Apache-2.0). The upstream visualizer.py pulled pandas/pyecharts at import; this
keeps ONLY render_drawio_to_html (stdlib: json/html/os). The AGENT generates the
mxGraphModel XML (causal/transmission chain); this renders it to a viewable HTML.

CLI: echo '<mxGraphModel>...' | python3 drawio_render.py <out.html> ["Title"]
"""
import html
import json
import os
import sys


def render_drawio_to_html(xml_content: str, filename: str, title: str = "Logic Diagram") -> str:
    """Wrap Draw.io mxGraphModel XML in a self-rendering HTML viewer page."""
    config = {
        "highlight": "#0000ff",
        "nav": True,
        "resize": True,
        "toolbar": "zoom",
        "xml": xml_content,
    }
    safe_json = html.escape(json.dumps(config), quote=True)
    page = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <title>{html.escape(title)}</title>
  <style>
    body {{ font-family: sans-serif; padding: 20px; }}
    .mxgraph {{ border: 1px solid #ddd; background: #fff; }}
  </style>
</head>
<body>
  <h2>{html.escape(title)}</h2>
  <div class="mxgraph" style="max-width:100%;border:1px solid transparent;" data-mxgraph='{safe_json}'></div>
  <script type="text/javascript" src="https://viewer.diagrams.net/js/viewer-static.min.js"></script>
</body>
</html>
"""
    d = os.path.dirname(filename)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(filename, "w", encoding="utf-8") as f:
        f.write(page)
    return filename


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "logic_chain.html"
    ttl = sys.argv[2] if len(sys.argv) > 2 else "Logic Diagram"
    xml = sys.stdin.read()
    print(render_drawio_to_html(xml, out, ttl))
