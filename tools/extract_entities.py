#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: OBSERVER v2 Phase 4 — grounded extraction via Google langextract + OpenAI/GPT. Two modes: `triples` (subject/relation/object, pipes into entity_graph.py) and `claims` (verbatim-grounded claims for hunt evidence packs). Pulls full article text via scrape_with_scrapling.py so extraction grounds against bodies, not 300-char SearXNG snippets.
# @jarvis-warning: OpenAI has NO controlled-generation schema guarantee (Gemini-only) — MUST keep fence_output=True + use_schema_constraints=False. Char offsets are into the STRIPPED text, not raw HTML. Named-private-individual guardrail is heuristic and load-bearing for SOUL compliance — do not remove; tune via PERSON_ROLE_HINTS / ORG_HINTS only. Never paraphrase evidence spans (breaks grounding).
# @jarvis-why: langextract integration (2026-05-30). map/hunt previously asked the model to extract triples/claims freehand with no schema and no provenance; this adds schema-enforced, char-grounded extraction wired to the GPT backend (OPENAI_API_KEY in ~/.openclaw/.env). Backend = OpenAI (langextract-native); Claude would need a custom provider plugin + a key that doesn't exist in the workspace.
# @jarvis-next: Confirm OBSERVER_EXTRACT_MODEL against the live OpenAI model list (default is gpt-4o-2024-11-20). Review n_dropped_guardrail / _meta.dropped on first real runs to tune the person-name heuristic.
# @jarvis-verify: ~/.openclaw/osint/extract/.venv/bin/python ~/.openclaw/workspace/observer/tools/extract_entities.py triples --in /tmp/sample.txt --title smoke | ~/.openclaw/osint/intel/.venv/bin/python ~/.openclaw/workspace/observer/tools/entity_graph.py - /tmp/smoke.html
"""
extract_entities.py — grounded extraction (langextract + OpenAI/GPT) for OBSERVER.

Runs on the dedicated extract venv:
  ~/.openclaw/osint/extract/.venv/bin/python

Modes:
  triples   → {title, triples:[[s,r,o],...], _grounded:[...], _meta:{...}}  (feeds entity_graph.py)
  claims    → {source_url, title, claims:[{claim,evidence,char_start,char_end,...}], _meta:{...}}  (feeds hunt packs)

Input (one of):
  --url URL   auto-scrape full text via scrape_with_scrapling.py, strip HTML, extract
  --in PATH   read pre-fetched text (plain) or JSON {"text":..,"url":..}
  -           read the same from stdin

Backend: OpenAI. Key OPENAI_API_KEY sourced from ~/.openclaw/.env. Model via
OBSERVER_EXTRACT_MODEL (default gpt-4o-2024-11-20). fence_output=True +
use_schema_constraints=False because the schema guarantee is Gemini-only.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from html.parser import HTMLParser

# --- config ----------------------------------------------------------------

ENV_PATH = os.path.expanduser("~/.openclaw/.env")
# Backend = PolyLLM HTTP shim (free local provider pool: groq/cerebras/nvidia/gemini).
# model_id "polyllm-<tier>" selects a PolyLLM tier; see polyllm_provider.py. Override
# with OBSERVER_EXTRACT_MODEL (e.g. "gpt-4o-2024-11-20" once OpenAI is funded, or
# "gemini-2.5-flash" with a Gemini key).
DEFAULT_MODEL = "polyllm-fast"
SCRAPER = os.path.expanduser(
    "~/Documents/Claude/Projects/CLAUDE_TO_JARVIS/work/ops/scrape_with_scrapling.py"
)
SCRAPER_PY = "/opt/homebrew/bin/python3.11"  # scrapling lives on homebrew py3.11, not our venv
STEALTH_MCP = os.path.expanduser(
    "~/.openclaw/mcp/bouncy-stealth-mcp/target/release/bouncy-stealth-mcp"
)
DEFAULT_MAX_CHARS = 24000


def log(msg):
    print(f"[extract] {msg}", file=sys.stderr)


def load_env():
    """Source ~/.openclaw/.env into os.environ (subprocess won't inherit it)."""
    if not os.path.exists(ENV_PATH):
        return
    with open(ENV_PATH) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


# --- scraping + html->text -------------------------------------------------

class _TextStripper(HTMLParser):
    """Stdlib HTML -> readable text. Drops script/style/noscript; block tags -> newlines."""

    _SKIP = {"script", "style", "noscript", "template", "svg", "head"}
    _BLOCK = {
        "p", "div", "section", "article", "header", "footer", "li", "ul", "ol",
        "h1", "h2", "h3", "h4", "h5", "h6", "br", "tr", "table", "blockquote", "main",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._buf = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag in self._BLOCK:
            self._buf.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag in self._BLOCK:
            self._buf.append("\n")

    def handle_data(self, data):
        if self._skip_depth == 0:
            self._buf.append(data)

    def get_text(self):
        text = "".join(self._buf)
        text = re.sub(r"[ \t\f\v]+", " ", text)
        text = re.sub(r" *\n[ \n]*", "\n", text)
        return text.strip()


def html_to_text(html: str) -> str:
    p = _TextStripper()
    try:
        p.feed(html)
    except Exception as e:  # malformed HTML — keep what we parsed
        log(f"html parse warning: {e}")
    return p.get_text()


def scrape_url(url: str, stealth: bool = False) -> dict:
    """Return {'text':..., 'url':...} for a URL. Default scraper = scrapling (stealthy headers)."""
    if stealth:
        if os.environ.get("OBSERVER_STEALTH_OK") != "1":
            sys.exit(_die("stealth_not_authorized",
                          "--stealth requires OBSERVER_STEALTH_OK=1 (Andy's per-request OK)."))
        return _scrape_stealth(url)
    try:
        out = subprocess.run(
            [SCRAPER_PY, SCRAPER, "full", url],
            capture_output=True, text=True, timeout=90,
        )
    except subprocess.TimeoutExpired:
        sys.exit(_die("scrape_timeout", f"scrapling timed out on {url}"))
    if out.returncode != 0:
        sys.exit(_die("scrape_failed", out.stderr.strip()[:500] or "non-zero exit"))
    tmp_path = out.stdout.strip().splitlines()[-1] if out.stdout.strip() else ""
    if not tmp_path or not os.path.exists(tmp_path):
        sys.exit(_die("scrape_no_output", f"scraper did not produce a file (stdout={out.stdout[:200]!r})"))
    data = json.load(open(tmp_path))
    if data.get("error"):
        sys.exit(_die("scrape_error", json.dumps(data)[:500]))
    text = html_to_text(data.get("html", "") or "")
    if not text:
        sys.exit(_die("scrape_empty", f"no text extracted from {url} (status={data.get('status')})"))
    return {"text": text, "url": url, "title": data.get("title", "")}


def _scrape_stealth(url: str) -> dict:
    """Authorized stealth path — single-shot cloak read (HTML), then strip."""
    try:
        out = subprocess.run([STEALTH_MCP, "--smoke", url], capture_output=True, text=True, timeout=120)
    except Exception as e:
        sys.exit(_die("stealth_failed", str(e)))
    # --smoke prints JSON-ish with html; be defensive
    html = ""
    try:
        payload = json.loads(out.stdout)
        html = payload.get("html", "") if isinstance(payload, dict) else ""
    except Exception:
        html = out.stdout
    text = html_to_text(html)
    if not text:
        sys.exit(_die("stealth_empty", f"stealth read produced no text for {url}"))
    return {"text": text, "url": url, "title": ""}


# --- guardrail: drop relations about a named private individual --------------

ORG_HINTS = re.compile(
    r"\b(inc|corp|ltd|llc|co|company|group|bank|ministry|department|agency|council|"
    r"committee|party|army|navy|air ?force|forces|police|court|university|institute|"
    r"fund|treasury|reserve|commission|union|nations|republic|kingdom|state|states|"
    r"government|administration|bureau|office|coalition|alliance|organization|"
    r"organisation|federation|authority|board|news|times|post|press|reuters|bloomberg|"
    r"bbc|cnn|associated press|ap|afp|center|centre|foundation|museum|association|"
    r"society|league|network|college|school|hospital|church|academy|institution|"
    r"systems|holdings|partners|capital|ventures|technologies|motors|airlines|"
    r"energy|media|studios|records|sachs|stanley|enterprises|industries|"
    r"international|national|global|service|services|trust|club|center|hall)\b",
    re.I,
)
ROLE_HINTS = re.compile(
    r"\b(president|prime minister|pm|minister|senator|secretary|chancellor|premier|"
    r"governor|mayor|ambassador|general|admiral|colonel|king|queen|prince|princess|"
    r"emir|sultan|pope|chairman|chairwoman|chair|ceo|cfo|director|spokesman|"
    r"spokeswoman|spokesperson|representative|congressman|congresswoman|mp|"
    r"commissioner|justice|judge|official|leader|head of)\b",
    re.I,
)
# A bare personal name: 2-3 Title-Case tokens, optional middle initial.
PERSON_NAME = re.compile(r"^[A-Z][a-z'’.-]+(?: [A-Z]\.?)?(?: [A-Z][a-z'’.-]+){1,2}$")

_PUBLIC_FIGURES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public_figures.txt")
_pf_cache = None  # (full_names:set, surnames:set)


def _public_figures():
    """Load + cache the editable public-figure allowlist (full names + surnames, lowercased)."""
    global _pf_cache
    if _pf_cache is not None:
        return _pf_cache
    full, surnames = set(), set()
    try:
        with open(_PUBLIC_FIGURES_FILE) as f:
            for line in f:
                name = line.split("#", 1)[0].strip()
                if not name:
                    continue
                full.add(name.lower())
                tokens = name.lower().split()
                if tokens and len(tokens[-1]) > 3:  # distinctive surname only
                    surnames.add(tokens[-1])
    except OSError:
        pass  # missing file → empty allowlist, heuristic still applies
    _pf_cache = (full, surnames)
    return _pf_cache


def is_public_figure(entity: str) -> bool:
    e = (entity or "").strip().lower()
    if not e:
        return False
    full, surnames = _public_figures()
    if e in full:
        return True
    toks = e.split()
    return bool(toks) and toks[-1] in surnames  # surname match: "Putin" / "President Putin"


def is_named_private_individual(entity: str) -> bool:
    """Conservative: True only when the string looks like a bare personal name with
    NO org token, NO public-role/title token, and NOT in the public-figure allowlist.
    Countries, orgs, titled officials, and allowlisted public figures pass through."""
    e = (entity or "").strip()
    if not e or " " not in e:
        return False  # single tokens (Iran, Google) are never treated as private people
    if ORG_HINTS.search(e) or ROLE_HINTS.search(e) or is_public_figure(e):
        return False
    return bool(PERSON_NAME.match(e))


# --- few-shot examples + prompts -------------------------------------------

def _examples(lx):
    from langextract import data as D
    triples = [
        D.ExampleData(
            text=("The US Treasury imposed new sanctions on Iran's shipping sector on Tuesday, "
                  "and China criticized the move at the UN Security Council."),
            extractions=[
                D.Extraction(extraction_class="triple",
                             extraction_text="imposed new sanctions on Iran's shipping sector",
                             attributes={"subject": "US Treasury", "relation": "sanctions",
                                         "object": "Iran shipping sector"}),
                D.Extraction(extraction_class="triple",
                             extraction_text="China criticized the move at the UN Security Council",
                             attributes={"subject": "China", "relation": "criticizes",
                                         "object": "US sanctions"}),
            ],
        ),
    ]
    claims = [
        D.ExampleData(
            text=("Reuters reported that the central bank raised its benchmark rate to 6.5%, "
                  "the third hike this year, citing persistent inflation."),
            extractions=[
                D.Extraction(extraction_class="claim",
                             extraction_text="the central bank raised its benchmark rate to 6.5%",
                             attributes={"claim": "Central bank raised benchmark rate to 6.5%",
                                         "claim_type": "figure", "entities": "central bank"}),
                D.Extraction(extraction_class="claim",
                             extraction_text="the third hike this year",
                             attributes={"claim": "This is the third rate hike this year",
                                         "claim_type": "event", "entities": "central bank"}),
            ],
        ),
    ]
    return {"triples": triples, "claims": claims}


PROMPTS = {
    "triples": (
        "Extract factual (subject, relation, object) relationships between entities "
        "(countries, organizations, institutions, officials by title). For each, copy the "
        "supporting span VERBATIM from the source into extraction_text — never paraphrase it. "
        "Put subject, relation (a short verb phrase), and object in attributes. "
        "Do NOT extract relationships whose subject or object is a private individual named by "
        "personal name; aggregate or use their role/organization instead."
    ),
    "claims": (
        "Extract discrete factual claims (events, statements, figures, relationships). For each, "
        "copy the supporting span VERBATIM from the source into extraction_text — never paraphrase "
        "it. In attributes set: claim (a one-sentence assertion), claim_type "
        "(event|statement|figure|relationship), and entities (comma-separated key entities). "
        "Do NOT extract claims about a private individual named by personal name."
    ),
}


# --- extraction core --------------------------------------------------------

def _die(code, detail):
    print(json.dumps({"error": code, "detail": detail}))
    return 1


def preflight_backend(model):
    """For the PolyLLM backend, fail fast with a clear message if the shim is down."""
    if not model.startswith("polyllm"):
        return
    endpoint = (os.environ.get("POLYLLM_ENDPOINT") or "http://127.0.0.1:8765").rstrip("/")
    try:
        import urllib.request
        with urllib.request.urlopen(f"{endpoint}/healthz", timeout=4) as r:
            if b'"ok"' not in r.read():
                raise RuntimeError("not ok")
    except Exception as e:  # noqa: BLE001
        sys.exit(_die(
            "polyllm_shim_down",
            f"PolyLLM shim not reachable at {endpoint} ({e}). Start it: "
            "~/Agent_Generator/mcp/polyllm/Scripts/start_http_shim.sh"))


def _extract_once(text, mode, model):
    import langextract as lx
    if model.startswith("polyllm"):
        import polyllm_provider  # noqa: F401 — registers the PolyLLM provider
    return lx.extract(
        text_or_documents=text,
        prompt_description=PROMPTS[mode],
        examples=_examples(lx)[mode],
        model_id=model,
        fence_output=True,          # non-Gemini emits ```json fenced output
        use_schema_constraints=False,  # controlled-generation schema is Gemini-only
    )


def extract_and_build(text, mode, model, source_url, tries=3):
    """Extract + build, retrying on exception OR empty USABLE output (model variance:
    groq occasionally returns a malformed/unkeyed extraction shape that builds to nothing)."""
    last_err = None
    for attempt in range(1, tries + 1):
        try:
            doc = _extract_once(text, mode, model)
        except Exception as e:  # noqa: BLE001 — defend the whole extract call
            last_err = e
            log(f"attempt {attempt}: extract failed: {e}")
            continue
        if mode == "triples":
            triples, grounded, meta = build_triples(doc, source_url)
            if triples:
                return ("triples", triples, grounded, meta)
        else:
            claims, meta = build_claims(doc, source_url)
            if claims:
                return ("claims", claims, meta)
        last_err = f"{len(doc.extractions)} raw extractions but none usable"
        log(f"attempt {attempt}: {last_err}, retrying")
    sys.exit(_die("extraction_failed", str(last_err)))


def _offsets(ex, text):
    """Return (start, end, grounded_bool). Prefer langextract's char_interval; fall back to find()."""
    ci = getattr(ex, "char_interval", None)
    if ci is not None and ci.start_pos is not None and ci.end_pos is not None:
        return ci.start_pos, ci.end_pos, True
    span = (ex.extraction_text or "")
    idx = text.find(span) if span else -1
    if idx >= 0:
        return idx, idx + len(span), True
    return None, None, False


def build_triples(doc, source_url):
    triples, grounded, dropped, ungrounded = [], [], [], 0
    for ex in doc.extractions:
        a = ex.attributes or {}
        s, rel, o = a.get("subject"), a.get("relation", ""), a.get("object")
        if not s or not o:
            continue
        if is_named_private_individual(s) or is_named_private_individual(o):
            dropped.append({"subject": s, "relation": rel, "object": o})
            continue
        triples.append([str(s), str(rel), str(o)])
        start, end, ok = _offsets(ex, doc.text)
        if not ok:
            ungrounded += 1
        # Quote the VERBATIM source span (char_interval aligns to source); the model's
        # extraction_text can drift (casing/length), so prefer the real source slice.
        evidence = doc.text[start:end] if (ok and start is not None) else ex.extraction_text
        grounded.append({
            "subject": s, "relation": rel, "object": o,
            "evidence": evidence, "char_start": start, "char_end": end,
            "grounded": ok, "source_url": source_url,
        })
    meta = {"mode": "triples", "n_extractions": len(triples),
            "n_grounded": sum(1 for g in grounded if g["grounded"]),
            "n_ungrounded": ungrounded, "n_dropped_guardrail": len(dropped),
            "dropped": dropped}
    return triples, grounded, meta


def build_claims(doc, source_url):
    claims, dropped, ungrounded, seen = [], [], 0, set()
    for ex in doc.extractions:
        a = ex.attributes or {}
        claim = (a.get("claim") or ex.extraction_text or "").strip()
        if len(claim) < 8:  # drop degenerate fragments (stray tokens/punctuation)
            continue
        key = claim.lower()
        if key in seen:  # dedup repeated claims (model sometimes double-emits)
            continue
        seen.add(key)
        ents = a.get("entities", "")
        ent_list = [e.strip() for e in ents.split(",") if e.strip()] if isinstance(ents, str) else [e for e in (ents or []) if e]
        if any(is_named_private_individual(e) for e in ent_list):
            dropped.append({"claim": claim})
            continue
        start, end, ok = _offsets(ex, doc.text)
        if not ok:
            ungrounded += 1
        evidence = doc.text[start:end] if (ok and start is not None) else ex.extraction_text
        claims.append({
            "claim": claim, "evidence": evidence,
            "char_start": start, "char_end": end, "grounded": ok,
            "claim_type": a.get("claim_type", ""), "entities": ent_list,
        })
    meta = {"mode": "claims", "n_extractions": len(claims),
            "n_grounded": sum(1 for c in claims if c["grounded"]),
            "n_ungrounded": ungrounded, "n_dropped_guardrail": len(dropped),
            "dropped": dropped}
    return claims, meta


# --- input handling ---------------------------------------------------------

_DOCAI_PY = os.path.expanduser("~/.openclaw/mcp/docai/.venv/bin/python")
_DOCAI_CLI = os.path.expanduser("~/.openclaw/mcp/docai/cli.py")
_DOC_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp")


def docai_markdown(path: str) -> str:
    """Route a PDF/image through the docai ladder (opendataloader -> surya OCR) and return its markdown.

    Runs out of process in docai's own venv (which holds torch/surya). Falls back to '' on any failure
    so the caller can decide; the extract pipeline then simply finds no text to ground against.
    """
    if not os.path.exists(_DOCAI_PY):
        sys.stderr.write("[extract] docai not installed — run ~/.openclaw/mcp/docai/setup.sh\n")
        return ""
    try:
        out = subprocess.run([_DOCAI_PY, _DOCAI_CLI, path, "--goal", "markdown"],
                             capture_output=True, text=True, timeout=300)
        res = json.loads(out.stdout) if out.stdout.strip() else {}
        if not res.get("ok"):
            sys.stderr.write(f"[extract] docai: {res.get('error') or 'no text extracted'}\n")
        return (res.get("markdown") or res.get("text") or "").strip()
    except Exception as exc:
        sys.stderr.write(f"[extract] docai failed: {exc}\n")
        return ""


def read_input(args):
    if args.url:
        rec = scrape_url(args.url, stealth=args.stealth)
        return rec["text"], rec["url"], rec.get("title", "")
    # Documents (PDF/image): route through the docai ladder for real structured text + tables to ground
    # against — never read the raw bytes as text.
    if args.infile and args.infile != "-" and os.path.splitext(args.infile)[1].lower() in _DOC_EXTS:
        return docai_markdown(args.infile), "", os.path.basename(args.infile)
    raw = sys.stdin.read() if args.infile == "-" else open(args.infile).read()
    raw = raw.strip()
    if raw.startswith("{"):
        try:
            obj = json.loads(raw)
            return obj.get("text", ""), obj.get("url", ""), obj.get("title", "")
        except json.JSONDecodeError:
            pass
    return raw, "", ""


def main():
    ap = argparse.ArgumentParser(description="Grounded extraction (langextract + OpenAI) for OBSERVER.")
    ap.add_argument("mode", choices=["triples", "claims"])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--url", help="scrape this URL for full text")
    src.add_argument("--in", dest="infile", help="read text/JSON from file ('-' for stdin)")
    ap.add_argument("--title", default="")
    ap.add_argument("--model", default=os.environ.get("OBSERVER_EXTRACT_MODEL", DEFAULT_MODEL))
    ap.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    ap.add_argument("--stealth", action="store_true",
                    help="escalate scrape to bouncy-stealth-mcp (needs OBSERVER_STEALTH_OK=1)")
    ap.add_argument("--out-grounded", help="also write the grounded sidecar JSON to this path")
    args = ap.parse_args()

    load_env()
    # Backend-specific credential preflight. PolyLLM needs no key (loopback shim);
    # OpenAI / Gemini model ids need their respective env keys.
    if args.model.startswith("polyllm"):
        preflight_backend(args.model)
    elif args.model.startswith("gpt") and not os.environ.get("OPENAI_API_KEY"):
        sys.exit(_die("no_openai_key", f"OPENAI_API_KEY not found (looked in {ENV_PATH})"))
    elif args.model.startswith("gemini") and not (
        os.environ.get("LANGEXTRACT_API_KEY") or os.environ.get("GEMINI_API_KEY")
    ):
        sys.exit(_die("no_gemini_key", "GEMINI_API_KEY / LANGEXTRACT_API_KEY not found"))

    text, source_url, scraped_title = read_input(args)
    if not text.strip():
        sys.exit(_die("empty_input", "no text to extract from"))
    if len(text) > args.max_chars:
        log(f"truncating input {len(text)} -> {args.max_chars} chars")
        text = text[: args.max_chars]

    title = args.title or scraped_title or "Entity / Logic Chain"
    built = extract_and_build(text, args.mode, args.model, source_url)

    if built[0] == "triples":
        _, triples, grounded, meta = built
        meta["model"] = args.model
        out = {"title": title, "triples": triples, "_grounded": grounded, "_meta": meta}
        if args.out_grounded:
            json.dump({"title": title, "grounded": grounded, "_meta": meta},
                      open(args.out_grounded, "w"), indent=2, ensure_ascii=False)
    else:
        _, claims, meta = built
        meta["model"] = args.model
        out = {"source_url": source_url, "title": title, "claims": claims, "_meta": meta}
        if args.out_grounded:
            json.dump(out, open(args.out_grounded, "w"), indent=2, ensure_ascii=False)

    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
