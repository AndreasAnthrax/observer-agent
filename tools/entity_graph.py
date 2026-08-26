#!/usr/bin/env python3
"""OBSERVER v2 — entity / logic-chain graph builder (Phase 2).

The AGENT (LLM) extracts (subject, relation, object) triples from news/OSINT.
This turns them into a NetworkX graph, lays it out, and emits Draw.io mxGraphModel
XML — which logic_visualizer/drawio_render.py renders to a viewable HTML.

This is the NER+graph path (NOT city2graph — that's geospatial-only). Entity
extraction is done upstream by the model; this owns layout + graph + diagram.

Input JSON (stdin or file): {"triples": [["US","sanctions","Iran"], ...],
                             "title": "Iran escalation chain"}
CLI: python3 entity_graph.py [triples.json] [out.html]
"""
import html as _html
import json
import sys

import networkx as nx


def build_graph(triples):
    g = nx.DiGraph()
    for t in triples:
        if len(t) == 3:
            s, rel, o = t
        elif len(t) == 2:
            s, o = t
            rel = ""
        else:
            continue
        g.add_node(str(s))
        g.add_node(str(o))
        g.add_edge(str(s), str(o), label=str(rel))
    return g


def graph_to_drawio_xml(g, canvas=(960, 640)):
    """Spring-layout the graph and emit mxGraphModel XML."""
    if g.number_of_nodes() == 0:
        return "<mxGraphModel><root><mxCell id=\"0\"/><mxCell id=\"1\" parent=\"0\"/></root></mxGraphModel>"
    pos = nx.spring_layout(g, seed=7, k=1.2)  # deterministic
    xs = [p[0] for p in pos.values()]
    ys = [p[1] for p in pos.values()]
    minx, maxx = min(xs), max(xs)
    miny, maxy = min(ys), max(ys)
    W, H = canvas
    pad, nw, nh = 60, 150, 44

    def sx(x):
        return pad + (0 if maxx == minx else (x - minx) / (maxx - minx)) * (W - 2 * pad - nw)

    def sy(y):
        return pad + (0 if maxy == miny else (y - miny) / (maxy - miny)) * (H - 2 * pad - nh)

    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    nid = {}
    for i, n in enumerate(g.nodes(), start=2):
        nid[n] = str(i)
        x, y = pos[n]
        style = "rounded=1;whiteSpace=wrap;html=1;fillColor=#dae8fc;strokeColor=#6c8ebf;"
        cells.append(
            f'<mxCell id="{i}" value="{_html.escape(str(n))}" style="{style}" vertex="1" parent="1">'
            f'<mxGeometry x="{sx(x):.0f}" y="{sy(y):.0f}" width="{nw}" height="{nh}" as="geometry"/></mxCell>'
        )
    eid = 1000
    for s, o, data in g.edges(data=True):
        eid += 1
        lbl = _html.escape(str(data.get("label", "")))
        cells.append(
            f'<mxCell id="e{eid}" value="{lbl}" style="endArrow=block;html=1;" edge="1" parent="1" '
            f'source="{nid[s]}" target="{nid[o]}"><mxGeometry relative="1" as="geometry"/></mxCell>'
        )
    return f"<mxGraphModel><root>{''.join(cells)}</root></mxGraphModel>"


def main():
    src = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] != "-" else None
    out = sys.argv[2] if len(sys.argv) > 2 else "entity_graph.html"
    payload = json.load(open(src)) if src else json.load(sys.stdin)
    g = build_graph(payload.get("triples", []))
    xml = graph_to_drawio_xml(g)
    # render via the lifted visualizer
    sys.path.insert(0, __file__.rsplit("/", 1)[0] + "/logic_visualizer")
    from drawio_render import render_drawio_to_html
    path = render_drawio_to_html(xml, out, payload.get("title", "Entity / Logic Chain"))
    print(json.dumps({"nodes": g.number_of_nodes(), "edges": g.number_of_edges(), "html": path}))


if __name__ == "__main__":
    main()
