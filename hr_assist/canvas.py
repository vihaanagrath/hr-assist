"""Draws the agent as a node-and-wire workflow (the Backend page), in the style of a flow builder.

The picture is generated from the real pipeline: node settings come from config.py, and when a
message trace is supplied the nodes that actually ran are lit up and show their real input and output.
It is view-only: the flow is defined in pipeline.py, not by dragging nodes.
"""
import html
import json

from . import config

KIND = {  # colour and label per kind of node
    "io": ("#475569", "Chat"), "guard": ("#b45309", "Guardrail · code"), "model": ("#7c3aed", "Claude · model"),
    "code": ("#0f766e", "Logic · code"), "rag": ("#2563eb", "RAG · code"), "data": ("#be185d", "Data store"),
    "records": ("#c2410c", "Live records · code"), "out": ("#15803d", "Action · code"),
}
W, H = 196, 92


def _esc(x) -> str:
    return html.escape(str(x))


def _kv(rows) -> str:
    return "<table>" + "".join(f"<tr><td>{_esc(k)}</td><td>{v}</td></tr>" for k, v in rows) + "</table>"


def _list(items) -> str:
    return "<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>" if items else "<p class='mut'>None.</p>"


def _stage(trace, prefix) -> str:
    return " ".join(_esc(s["detail"]) for s in (trace or {}).get("stages", []) if s["stage"].startswith(prefix))


# --------------------------------------------------------------------------------------------- message flow
def message_flow(trace: dict | None, n_chunks: int) -> dict:
    t = trace or {}
    route, stages = t.get("route", ""), [s["stage"] for s in t.get("stages", [])]
    ran = lambda p: any(s.startswith(p) for s in stages)
    r, rec, router = t.get("retrieval"), t.get("records"), t.get("router") or {}
    live = bool(trace)

    def hits_table(key=None):
        if not r:
            return ""
        rows = r["hits"] if not key else sorted([h for h in r["hits"] if h.get(key)], key=lambda h: h[key])
        head = "<tr><th>Section</th><th>Sim.</th><th>Vector&nbsp;#</th><th>Keyword&nbsp;#</th><th>Fused</th></tr>"
        body = "".join(f"<tr><td>{_esc(h['label'])}</td><td>{h['dense_sim'] or '-'}</td><td>{h['dense_rank'] or '-'}</td>"
                       f"<td>{h['bm25_rank'] or '-'}</td><td>{h['rrf']:.4f}</td></tr>" for h in rows)
        return f"<table class='grid'>{head}{body}</table>"

    nodes = [
        dict(id="msg", kind="io", x=20, y=170, title="Employee message", sub="Text, optional file upload",
             file="ui/employee.py", on=live,
             what="The chat box. The signed-in employee ID is attached by the app, not typed by the user.",
             live=_kv([("Message", _esc(t.get("message", "")))]) if live else ""),
        dict(id="checks", kind="guard", x=20, y=320, title="Input checks", sub="Mask secrets · block injection",
             file="hr_assist/guardrails.py", on=live,
             what="Runs before any model call. Masks OTPs, card and ID numbers. Detects prompt-injection phrases and "
                  "stops the message there. Strips instruction-like text from uploaded files. Flags sensitive topics.",
             settings=[("Max message", f"{config.MAX_MESSAGE_CHARS} characters"), ("Max upload", f"{config.MAX_UPLOAD_CHARS} characters")],
             live=_stage(t, "1.")),
        dict(id="gate", kind="code", x=235, y=60, title="Confirm / cancel gate", sub="Explicit yes or no only",
             file="hr_assist/pipeline.py", on=live and not ran("2.") and route in ("ticket_created", "draft_cancelled", "handoff_created", "handoff_declined"),
             what="If a request summary or a handoff offer is waiting, only an explicit word such as 'confirm' or "
                  "'cancel' is accepted, and it is checked in code. The model cannot submit anything on its own reading.",
             live=f"Outcome: {_esc(route)}" if live else ""),
        dict(id="router", kind="model", x=235, y=320, title="Router", sub="Intent · rewritten query · records needed",
             file="hr_assist/llm.py → route()", on=ran("2."),
             what="First Claude call. Returns a structured decision (a fixed schema, not free text): the kind of "
                  "message, a stand-alone search query, sub-questions, which live records are needed, and request details.",
             settings=[("Model", config.CLAUDE_MODEL), ("Effort", config.ROUTER_EFFORT), ("Output", "Structured (RouterDecision schema)"),
                       ("Prompt", "prompts.py → ROUTER_SYSTEM")],
             live=_kv([(k, _esc(v)) for k, v in router.items()]) if router else ""),
        dict(id="path", kind="code", x=450, y=320, title="Choose the path", sub="Code decides, not the model",
             file="hr_assist/pipeline.py", on=ran("3."),
             what="Plain if/else in code picks the branch. Code overrides the model where safety matters: a "
                  "sensitive keyword always forces the sensitive path.",
             live=_stage(t, "3.") + (f" Outcome of this message: <b>{_esc(route)}</b>." if live else "")),
        dict(id="decline", kind="guard", x=665, y=20, title="Decline", sub="Adversarial · privacy · out of scope",
             file="hr_assist/pipeline.py", on=route in ("refuse_adversarial", "decline_privacy", "decline_scope", "decline_personal", "small_talk"),
             what="Fixed replies written in code. No retrieval and no answer call happen, so nothing can leak.",
             live=f"Outcome: {_esc(route)}" if live else ""),
        dict(id="hris", kind="data", x=665, y=140, title="Mock HR system", sub="CSV files · live · not embedded",
             file="hris_data/*.csv", on=bool(rec) or ran("4b"),
             what="employees, leave_credits, leave_requests, attendance, claims, holiday_calendar. This is live, "
                  "per-person data, so it is NOT in the vector store. It is read fresh on every question and a "
                  "confirmed leave request appends a row.",
             live=_kv([("Rows read", rec["rows_read"]), ("Kinds", _esc(", ".join(rec["kinds"])))]) if rec else ""),
        dict(id="records", kind="records", x=880, y=140, title="Records lookup", sub="Signed-in employee only",
             file="hr_assist/records.py", on=bool(rec) or ran("4b"),
             what="Filters the CSV rows by the employee ID from the sign-in (the model never supplies an ID) and "
                  "calculates balances in code: opening + credited − taken − pending. The result is handed to the "
                  "answer step as a citable document.",
             live=(_stage(t, "4b") + (_kv([(k, f"{v:g} day(s) available") for k, v in rec["available"].items()]) if rec and rec.get("available") else "")) if live else ""),
        dict(id="queries", kind="rag", x=665, y=290, title="Search queries", sub="Rewrite + original + sub-questions",
             file="hr_assist/pipeline.py → _retrieve()", on=bool(r),
             what="The search runs on the router's rewritten question, the employee's own words, and each "
                  "sub-question separately, so a two-topic question finds passages for both topics.",
             live=_list([_esc(q) for q in r["query"].split(" | ")]) if r else ""),
        dict(id="dense", kind="rag", x=880, y=260, title="Vector search", sub="Meaning · embeddings",
             file="hr_assist/retrieve.py", on=bool(r),
             what="The query is embedded with the same model as the chunks and the nearest chunks are fetched "
                  "from Chroma by cosine similarity.",
             settings=[("Embedding model", config.EMBED_MODEL + " (384 dims, local)"), ("Candidates", config.CANDIDATES), ("Metadata filter", "status = Current")],
             live=hits_table("dense_rank")),
        dict(id="bm25", kind="rag", x=880, y=372, title="Keyword search", sub="BM25 · exact terms",
             file="hr_assist/retrieve.py", on=bool(r),
             what="A classic keyword ranking over the same chunks. It catches exact terms such as 'comp-off' or "
                  "'POSH' that embeddings can miss.",
             settings=[("Algorithm", "BM25 (rank_bm25)"), ("Candidates", config.CANDIDATES)],
             live=hits_table("bm25_rank")),
        dict(id="store", kind="data", x=665, y=410, title="Vector store", sub=f"Chroma · {n_chunks} policy chunks",
             file="data/chroma", on=bool(r),
             what="Built once by the ingestion flow from the 14 policy and guide documents. Each chunk is one numbered "
                  "section with its metadata (document, version, status, effective date).",
             live=""),
        dict(id="fusion", kind="rag", x=1095, y=316, title="Fuse, filter, gate", sub="RRF · top passages · confidence",
             file="hr_assist/retrieve.py", on=bool(r),
             what="Reciprocal rank fusion merges the two rankings. Only Current documents are eligible. If the "
                  "best similarity is below the threshold the agent says it has no reliable source instead of guessing.",
             settings=[("RRF constant", config.RRF_K), ("Passages kept", config.TOP_K), ("Confidence threshold", config.MIN_DENSE_SIM)],
             live=(_kv([("Filter", _esc(r["filters"])), ("Confidence", _esc(r["reason"])), ("Passed gate", r["confident"])]) + hits_table()) if r else ""),
        dict(id="draft", kind="code", x=665, y=530, title="Request preparation", sub="Collect details · show summary",
             file="hr_assist/pipeline.py", on=route.startswith("draft") or route == "ticket_created",
             what="For leave, claims, attendance regularisation and grievances. Collects the missing details, "
                  "checks a leave request against the live balance, and shows a summary. Nothing is submitted "
                  "until the employee explicitly confirms.",
             live=f"Outcome: {_esc(route)}" if live else ""),
        dict(id="sensitive", kind="guard", x=880, y=530, title="Sensitive path", sub="Careful reply · offer a person",
             file="hr_assist/pipeline.py", on=route.startswith("handoff"),
             what="Harassment, discrimination, self-harm, pay disputes and similar. The agent explains the "
                  "reporting route only, never asks for details, never judges, and offers a person in HR.",
             live=f"Outcome: {_esc(route)}" if live else ""),
        dict(id="answer", kind="model", x=1310, y=170, title="Answer with citations", sub="Only from supplied documents",
             file="hr_assist/llm.py → answer()", on=ran("5."),
             what="Second Claude call. Each passage (and the employee's record, if one was read) is sent as a "
                  "separate document with citations switched on, so every claim comes back tied to an exact quote.",
             settings=[("Model", config.CLAUDE_MODEL), ("Effort", config.ANSWER_EFFORT), ("Citations", "enabled on every document"),
                       ("Prompt", "prompts.py → ANSWER_SYSTEM")],
             live=_stage(t, "5.")),
        dict(id="outchecks", kind="guard", x=1310, y=320, title="Output checks", sub="Verify quotes · remove false claims",
             file="hr_assist/guardrails.py", on=ran("6."),
             what="Every cited quote must really appear in the passage it points to. Sentences claiming an action "
                  "was taken are removed. Balance figures are checked against the record. No citation means no answer.",
             live=_stage(t, "6.") + (_list([f"<b>{_esc(c['label'])}</b><br><span class='mut'>“{_esc((c['quotes'] or [''])[0][:160])}”</span>" for c in t.get("citations", [])]) if t.get("citations") else "")),
        dict(id="tickets", kind="out", x=1310, y=530, title="Ticket / handoff", sub="Simulated · SQLite",
             file="hr_assist/db.py", on=bool(t.get("ticket_id") or t.get("handoff_id")),
             what="Creates a simulated request ticket or an HR handoff with the minimum information needed. A "
                  "confirmed leave request also appends a Pending row to the mock HR system.",
             live=_kv([("Ticket", _esc(t.get("ticket_id") or "-")), ("Handoff", _esc(t.get("handoff_id") or "-"))]) + _stage(t, "7.") if live else ""),
        dict(id="reply", kind="io", x=1525, y=320, title="Reply to employee", sub="Answer · sources · buttons",
             file="ui/employee.py", on=live,
             what="The reply with its sources. Everything shown has passed the output checks.",
             live=(_kv([("Outcome", _esc(route)), ("Time", f"{t.get('latency_ms', 0) / 1000:.1f} s"), ("Tokens (answer call)", _esc(t.get("usage") or "n/a"))])
                   + f"<div class='reply'>{_esc(t.get('reply', ''))}</div>") if live else ""),
        dict(id="audit", kind="out", x=1525, y=470, title="Audit log", sub="Every turn recorded",
             file="hr_assist/db.py", on=live,
             what="Stores the masked message, the outcome, the sources and every guardrail event.",
             live=_list([_esc(e) for e in t.get("events", [])]) if live else ""),
    ]
    edges = [("msg", "checks"), ("checks", "router"), ("checks", "gate"), ("checks", "decline"), ("router", "path"),
             ("path", "decline"), ("path", "records"), ("hris", "records"), ("path", "queries"), ("queries", "dense"),
             ("queries", "bm25"), ("store", "dense"), ("store", "bm25"), ("dense", "fusion"), ("bm25", "fusion"),
             ("path", "draft"), ("path", "sensitive"), ("records", "answer"), ("fusion", "answer"), ("answer", "outchecks"),
             ("outchecks", "reply"), ("decline", "reply"), ("draft", "tickets"), ("gate", "tickets"), ("sensitive", "tickets"),
             ("draft", "reply"), ("tickets", "reply"), ("reply", "audit"), ("draft", "hris"), ("sensitive", "answer")]
    return {"nodes": nodes, "edges": edges, "width": 1741, "height": 650}


# --------------------------------------------------------------------------------------------- ingestion flow
def ingestion_flow(stats: dict) -> dict:
    n = lambda **k: dict(on=True, live="", **k)
    nodes = [
        n(id="files", kind="data", x=20, y=140, title="Policy documents", sub=f"{stats['docs']} Markdown files",
          file="knowledge_base/*.md", what="The approved HR policies. Each starts with a header block: document ID, version, status, owner, effective date."),
        n(id="load", kind="rag", x=250, y=140, title="Load + read header", sub="Front matter → metadata",
          file="hr_assist/ingest.py → parse_front_matter()", what="Reads each file and separates the header fields from the body. The fields become the metadata stored with every chunk."),
        n(id="clean", kind="rag", x=480, y=140, title="Clean", sub="Strip notes and change tables",
          file="hr_assist/ingest.py → clean()", what="Removes the synthetic-data notice, document control tables and blank noise so only policy text is indexed."),
        n(id="chunk", kind="rag", x=710, y=140, title="Chunk by section", sub=f"{stats['chunks']} chunks · 1 per numbered section",
          file="hr_assist/ingest.py → chunk_document()", what="One chunk is one numbered section (for example '3. Casual Leave'). A rule stays together with its conditions and exceptions, which a fixed-size splitter would cut apart.",
          settings=[("Strategy", "Section-level (split on '## N.' headings)"), ("Citation label", "Document, version, section number and title")]),
        n(id="embed", kind="rag", x=940, y=60, title="Embed", sub="Text → 384-number vector",
          file="hr_assist/index.py → build_index()", what="Each chunk (with its document and section title prepended) is turned into a vector by a small local embedding model. No key or internet is needed.",
          settings=[("Model", config.EMBED_MODEL), ("Dimensions", 384)]),
        n(id="chroma", kind="data", x=1170, y=60, title="Vector store", sub="Chroma · cosine similarity",
          file="data/chroma", what="Stores every vector with its text and metadata (status, version, effective date). The status field is what lets the search ignore superseded documents."),
        n(id="bm25", kind="rag", x=940, y=230, title="Keyword index", sub="BM25 over the same chunks",
          file="hr_assist/retrieve.py", what="Built in memory at start-up from the same chunks, for the keyword half of the hybrid search."),
        n(id="json", kind="data", x=1170, y=230, title="chunks.json", sub="Human-readable copy",
          file="data/chunks.json", what="The same chunks as a plain file, so you can open it and show exactly what was indexed."),
        n(id="check", kind="guard", x=250, y=310, title="Consistency checker", sub="52 figure checks · cross-references",
          file="scripts/check_kb.py", what="Verifies that all 14 documents agree with each other on every figure, date and cross-reference before they are indexed."),
        n(id="hris", kind="records", x=710, y=380, title="Mock HR system (CSV)", sub="NOT ingested · read live instead",
          file="hris_data/*.csv", what="Employee leave, attendance and claims. Deliberately kept out of this flow: it changes all the time and is personal, so it is looked up by employee ID at question time and never embedded."),
    ]
    edges = [("files", "load"), ("load", "clean"), ("clean", "chunk"), ("chunk", "embed"), ("embed", "chroma"),
             ("chunk", "bm25"), ("chunk", "json"), ("files", "check")]
    return {"nodes": nodes, "edges": edges, "width": 1400, "height": 500}


# --------------------------------------------------------------------------------------------- drawing
def render(flow: dict, height: int = 640) -> str:
    pos = {n["id"]: n for n in flow["nodes"]}
    paths = []
    for a, b in flow["edges"]:
        A, B = pos[a], pos[b]
        x1, y1, x2, y2 = A["x"] + W, A["y"] + H / 2, B["x"], B["y"] + H / 2
        if x2 <= x1:      # a wire that goes backwards or straight down: leave from the bottom instead
            x1, y1, x2, y2 = A["x"] + W / 2, A["y"] + (H if B["y"] > A["y"] else 0), B["x"] + W / 2, B["y"] + (0 if B["y"] > A["y"] else H)
            d = f"M{x1},{y1} C{x1},{(y1 + y2) / 2} {x2},{(y1 + y2) / 2} {x2},{y2}"
        else:
            mid = (x1 + x2) / 2
            d = f"M{x1},{y1} C{mid},{y1} {mid},{y2} {x2},{y2}"
        on = A["on"] and B["on"]
        paths.append(f"<path d='{d}' class='{'wire on' if on else 'wire'}'/>")
    cards, details = [], {}
    for n in flow["nodes"]:
        colour, label = KIND[n["kind"]]
        cards.append(
            f"<div class='node {'on' if n['on'] else 'off'}' id='n-{n['id']}' data-id='{n['id']}' "
            f"style='left:{n['x']}px;top:{n['y']}px;--c:{colour}'>"
            f"<div class='kind'>{label}</div><div class='title'>{_esc(n['title'])}</div>"
            f"<div class='sub'>{_esc(n['sub'])}</div><span class='port in'></span><span class='port out'></span></div>")
        body = f"<div class='kind' style='color:{colour}'>{label}</div><h3>{_esc(n['title'])}</h3>"
        body += f"<p>{_esc(n['what'])}</p><div class='file'>{_esc(n['file'])}</div>"
        if n.get("settings"):
            body += "<h4>Settings</h4>" + _kv([(k, _esc(v)) for k, v in n["settings"]])
        if n.get("live"):
            body += "<h4>For this message</h4>" + n["live"]
        elif not n["on"]:
            body += "<p class='mut'>This step did not run for the selected message.</p>"
        details[n["id"]] = body
    first = next((n["id"] for n in flow["nodes"] if n["on"]), flow["nodes"][0]["id"])
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
*{{box-sizing:border-box}} body{{margin:0;font-family:Inter,-apple-system,Segoe UI,Roboto,sans-serif;color:#0f172a;background:#fff}}
.wrap{{display:flex;height:{height}px;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden}}
.stage{{flex:1;overflow:auto;cursor:grab;background:#f8fafc;background-image:radial-gradient(#cbd5e1 1px,transparent 1px);background-size:18px 18px;position:relative}}
.board{{position:relative;transform-origin:0 0;width:{flow['width']}px;height:{flow['height']}px}}
svg{{position:absolute;left:0;top:0;width:{flow['width']}px;height:{flow['height']}px;pointer-events:none}}
.wire{{fill:none;stroke:#cbd5e1;stroke-width:2}} .wire.on{{stroke:#2563eb;stroke-width:2.6;stroke-dasharray:7 5;animation:flow 1s linear infinite}}
@keyframes flow{{to{{stroke-dashoffset:-12}}}}
.node{{position:absolute;width:{W}px;height:{H}px;background:#fff;border:1px solid #e2e8f0;border-top:4px solid var(--c);border-radius:10px;
padding:8px 11px;cursor:pointer;box-shadow:0 1px 2px rgba(15,23,42,.06);transition:box-shadow .15s,transform .15s}}
.node:hover{{transform:translateY(-1px);box-shadow:0 6px 16px rgba(15,23,42,.12)}} .node.off{{opacity:.42}}
.node.on{{box-shadow:0 0 0 2px color-mix(in srgb,var(--c) 30%,transparent),0 4px 12px rgba(15,23,42,.10)}}
.node.sel{{outline:2.5px solid var(--c);outline-offset:2px;opacity:1}}
.kind{{font-size:10px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:var(--c)}}
.title{{font-size:14px;font-weight:650;margin-top:3px}} .sub{{font-size:11.5px;color:#64748b;margin-top:3px;line-height:1.3}}
.port{{position:absolute;top:{H / 2 - 9}px;width:10px;height:10px;border-radius:50%;background:#fff;border:2px solid var(--c)}}
.port.in{{left:-6px}} .port.out{{right:-6px}}
.side{{width:340px;flex:none;border-left:1px solid #e2e8f0;overflow:auto;padding:16px 18px;font-size:13px;line-height:1.5;background:#fff}}
.side h3{{margin:4px 0 8px;font-size:17px}} .side h4{{margin:16px 0 6px;font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:#64748b}}
.side p{{margin:0 0 8px}} .mut{{color:#64748b}}
.file{{display:inline-block;font-family:ui-monospace,Menlo,monospace;font-size:11.5px;background:#f1f5f9;border-radius:6px;padding:3px 7px;color:#334155}}
table{{border-collapse:collapse;width:100%;font-size:12px}} td,th{{border-bottom:1px solid #eef2f7;padding:4px 6px 4px 0;text-align:left;vertical-align:top;word-break:break-word}}
td:first-child{{color:#64748b;white-space:nowrap;padding-right:10px}} table.grid td:first-child{{white-space:normal;color:#0f172a}} th{{color:#64748b;font-weight:600;font-size:11px}}
ul{{margin:0;padding-left:18px}} li{{margin-bottom:6px}}
.reply{{white-space:pre-wrap;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:8px 10px;margin-top:8px;font-size:12px;max-height:260px;overflow:auto}}
.legend{{position:sticky;left:10px;top:8px;margin:8px 0 0 10px;display:inline-flex;align-items:center;gap:12px;background:rgba(255,255,255,.92);border:1px solid #e2e8f0;border-radius:8px;padding:5px 10px;font-size:11px;color:#475569;z-index:5}}
.zoom{{display:inline-flex;gap:4px;margin-left:6px}}
.zoom button{{border:1px solid #e2e8f0;background:#fff;border-radius:6px;padding:3px 9px;font-size:12px;cursor:pointer;color:#334155}}
.legend i{{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:4px}}
</style></head><body><div class="wrap"><div class="stage" id="stage">
<div class="legend">{''.join(f"<span><i style='background:{c}'></i>{_esc(l)}</span>" for c, l in KIND.values())}<span class="zoom"><button onclick="step(1.15)">+</button><button onclick="step(.87)">−</button><button onclick="fit()">Fit</button></span></div>
<div class="board" id="board"><svg>{''.join(paths)}</svg>{''.join(cards)}</div></div>
<div class="side" id="side"></div></div>
<script>
const D = {json.dumps(details)};
const board = document.getElementById('board'), stage = document.getElementById('stage');
let zoom = 1;
function apply() {{ board.style.transform = 'scale(' + zoom + ')'; board.style.marginBottom = (-(1 - zoom) * {flow['height']}) + 'px';
  board.style.marginRight = (-(1 - zoom) * {flow['width']}) + 'px'; }}
function fit() {{ zoom = Math.min(1.1, Math.max(.45, (stage.clientWidth - 12) / {flow['width']})); apply(); }}
function step(f) {{ zoom = Math.min(1.6, Math.max(.4, zoom * f)); apply(); }}
let drag = null;
stage.addEventListener('mousedown', e => {{ if (e.target.closest('.node,.zoom')) return; drag = {{x: e.clientX, y: e.clientY, l: stage.scrollLeft, t: stage.scrollTop}}; stage.style.cursor = 'grabbing'; }});
window.addEventListener('mousemove', e => {{ if (!drag) return; stage.scrollLeft = drag.l - (e.clientX - drag.x); stage.scrollTop = drag.t - (e.clientY - drag.y); }});
window.addEventListener('mouseup', () => {{ drag = null; stage.style.cursor = 'grab'; }});
function pick(id) {{ document.querySelectorAll('.node').forEach(n => n.classList.toggle('sel', n.dataset.id === id));
  document.getElementById('side').innerHTML = D[id]; }}
document.querySelectorAll('.node').forEach(n => n.addEventListener('click', () => pick(n.dataset.id)));
window.addEventListener('resize', fit); fit(); pick('{first}');
</script></body></html>"""
