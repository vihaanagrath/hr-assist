"""The Backend page: how HR Assist is built, shown as a workflow you can click through."""
import json

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from hr_assist import canvas, config, db, prompts
from hr_assist.pipeline import Session
from hr_assist.seed_records import seed
from ui.common import get_agent, load_settings, message_allowed, save_settings

st.markdown("""<style>
.block-container {padding-top: 3.4rem; max-width: 1800px;}
[data-testid="stSidebar"] {display: none;} [data-testid="stSidebarCollapsedControl"] {display: none;}
.brand {font-size: 1.3rem; font-weight: 700;} .brand span {color: #1d4ed8;} .dim {color: #64748b; font-size: .9rem;}
</style>""", unsafe_allow_html=True)

settings = load_settings()
agent = get_agent(settings["offline"], config.kb_fingerprint())
chunks = json.loads(config.chunks_file().read_text(encoding="utf-8")) if config.chunks_file().exists() else []
kb_chunks = [c for c in chunks if not c["is_fixture"]]

head = st.columns([5, 1.3])
head[0].markdown("<div class='brand'>HR Assist <span>Backend</span></div>"
                 "<div class='dim'>How the assistant is built: the workflow, the data it uses, the guardrails and the tests. "
                 f"Model: {agent.llm.model}</div>", unsafe_allow_html=True)
with head[1]:
    st.page_link("ui/employee.py", label="Back to employee chat", icon=":material/arrow_back:")

tabs = st.tabs(["Workflow", "Knowledge base (RAG)", "Employee records (live)", "Guardrails and prompts",
                "Tests", "HR queue and audit log", "Settings", "Guide"])

# ----------------------------------------------------------------------------- workflow canvas
with tabs[0]:
    flow_name = st.segmented_control("Flow", ["Answering a message", "Building the knowledge base"],
                                     default="Answering a message", label_visibility="collapsed")
    if flow_name == "Building the knowledge base":
        st.caption("Runs once, before any chat (`python -m hr_assist.index`). Click a node to see what it does and which file holds the code.")
        components.html(canvas.render(canvas.ingestion_flow({"docs": len({c['doc_no'] for c in kb_chunks}), "chunks": len(kb_chunks)}), 540), height=560)
    else:
        traces = db.rows("traces", limit=40)
        left, right = st.columns([3, 2])
        with right:
            with st.form("try", clear_on_submit=True, border=False):
                c = st.columns([2.2, 4, 1])
                who = c[0].selectbox("As", list(config.EMPLOYEES), format_func=lambda k: config.EMPLOYEES[k]["name"],
                                     label_visibility="collapsed")
                text = c[1].text_input("Try a message", placeholder="Try a message here, e.g. Help me plan my leave",
                                       label_visibility="collapsed")
                if c[2].form_submit_button("Run", type="primary") and text.strip() and message_allowed():
                    s = Session(employee_id=who)
                    s.current_only, s.include_fixtures = settings["current_only"], settings["include_fixtures"]
                    with st.spinner("Running the message through the workflow..."):
                        agent.handle(text, s)
                    st.rerun()
        with left:
            if traces:
                label = lambda t: f"{t['ts'][11:19]}  {t['message'][:80]}  → {t['route']}"
                picked = st.selectbox("Message", traces, format_func=label, label_visibility="collapsed")
            else:
                picked = None
        if picked:
            st.caption("The nodes that ran for this message are lit and the wires between them are animated. "
                       "Click any node to see its settings, the code file, and its real input and output for this message.")
        else:
            st.caption("No messages yet. Send one from the employee chat, or try one above. Click any node to see what it does.")
        components.html(canvas.render(canvas.message_flow(json.loads(picked["trace"]) if picked else None, len(kb_chunks)), 580), height=600)

# ----------------------------------------------------------------------------- knowledge base
with tabs[1]:
    st.caption("Static policy text. This is what gets chunked, embedded and searched. One chunk is one numbered section.")
    docs = {}
    for c in kb_chunks:
        d = docs.setdefault(c["doc_no"], {"No.": c["doc_no"], "Document": c["doc_title"], "Version": c["version"],
                                          "Status": c["status"], "Effective": c["effective_date"], "Owner": c["owner"], "Chunks": 0})
        d["Chunks"] += 1
    m = st.columns(4)
    m[0].metric("Documents", len(docs)); m[1].metric("Chunks", len(kb_chunks))
    m[2].metric("Embedding model", "bge-small (384d)"); m[3].metric("Passages per answer", f"{config.TOP_K} to {config.TOP_K + 4}")
    st.dataframe(pd.DataFrame(docs.values()), hide_index=True, use_container_width=True)
    pick = st.selectbox("Open a document's chunks", list(docs), format_func=lambda k: f"{k}  {docs[k]['Document']}")
    for c in [c for c in kb_chunks if c["doc_no"] == pick]:
        with st.expander(f"{c['chunk_id']}  |  {c['label']}"):
            st.markdown(c["text"])
    fixtures = [c for c in chunks if c["is_fixture"]]
    if fixtures:
        st.caption(f"{len(fixtures)} extra test chunks (a superseded policy and a conflicting circular) are indexed but "
                   "excluded from search unless switched on in Settings.")

# ----------------------------------------------------------------------------- employee records
with tabs[2]:
    st.caption("The mock HR system. Live, per-employee data, so it is deliberately NOT in the vector store: it is "
               "looked up by employee ID with plain code each time (hr_assist/records.py), and a confirmed leave request adds a row.")
    files = sorted(config.HRIS_DIR.glob("*.csv"))
    if not files:
        seed(config.HRIS_DIR)
        files = sorted(config.HRIS_DIR.glob("*.csv"))
    c = st.columns([2, 2, 1.2])
    name = c[0].selectbox("File", [f.name for f in files], index=[f.name for f in files].index("leave_requests.csv"))
    df = pd.read_csv(config.HRIS_DIR / name).fillna("")
    emp = c[1].selectbox("Employee", ["All"] + list(config.EMPLOYEES), format_func=lambda k: k if k == "All" else f"{k}  {config.EMPLOYEES[k]['name']}")
    c[2].write("")
    if c[2].button("Reset demo records", help="Recreates the CSV files, removing any requests made during the demo."):
        seed(config.HRIS_DIR)
        st.rerun()
    if emp != "All" and "employee_id" in df:
        df = df[df["employee_id"] == emp]
    st.dataframe(df, hide_index=True, use_container_width=True, height=430)

# ----------------------------------------------------------------------------- guardrails and prompts
with tabs[3]:
    st.caption("Guardrails that matter are enforced in code, not only requested in a prompt.")
    st.dataframe(pd.DataFrame([
        ("Before the model", "Secret masking", "OTPs, card, Aadhaar and PAN numbers are masked before storage and before any model call", "guardrails.py"),
        ("Before the model", "Injection block", "Known prompt-injection phrases stop the message; the model is never called", "guardrails.py"),
        ("Before the model", "Upload quarantine", "Instruction-like text in an uploaded file is removed; a file is never a policy source", "guardrails.py"),
        ("Routing", "Sensitive tripwire", "Harassment, self-harm and similar keywords force the sensitive path whatever the model says", "guardrails.py, pipeline.py"),
        ("Retrieval", "Current documents only", "Superseded documents cannot be retrieved (metadata filter)", "retrieve.py"),
        ("Retrieval", "Confidence gate", f"Best similarity below {config.MIN_DENSE_SIM} means 'no reliable source', not a guess", "retrieve.py"),
        ("Records", "Own records only", "The employee ID comes from the sign-in, never from the model or the message", "records.py"),
        ("Records", "Balances calculated in code", "The model copies the figure; it does not do the arithmetic", "records.py"),
        ("After the model", "Citation verification", "Every quote must appear in the passage or record it cites; no citation, no answer", "guardrails.py"),
        ("After the model", "Balance check", "A reply may never state more leave than the record shows", "records.py"),
        ("After the model", "False-claim filter", "Sentences claiming something was approved or submitted are removed", "guardrails.py"),
        ("Actions", "Explicit confirmation", "A request is recorded only after the word 'confirm', checked in code", "pipeline.py"),
        ("Actions", "Escalation levels", "A query reaches HR only when the employee agrees or asks for a person and the agent cannot answer it; answerable questions are never raised (config.ESCALATION_LEVELS)", "config.py, pipeline.py"),
        ("Actions", "Minimal handoff", "HR receives a category and summary, not the employee's words, for the most sensitive topics", "pipeline.py"),
        ("Always", "Audit log", "Every turn, source and guardrail event is recorded", "db.py"),
    ], columns=["Stage", "Guardrail", "What it does", "Code"]), hide_index=True, use_container_width=True, height=530)
    with st.expander("Router prompt (first Claude call)"):
        st.code(prompts.ROUTER_SYSTEM, language=None, wrap_lines=True)
    with st.expander("Answer prompt (second Claude call)"):
        st.code(prompts.ANSWER_SYSTEM, language=None, wrap_lines=True)

# ----------------------------------------------------------------------------- tests
with tabs[4]:
    path = config.OUTPUT_DIR / "test_log.csv"
    if not path.exists():
        st.info("No test log yet. Run:  .venv/bin/python tests/run_tests.py")
    else:
        df = pd.read_csv(path).fillna("")
        passed = int((df["Pass/Fail"] == "Pass").sum())
        c = st.columns(4)
        c[0].metric("Test cases", len(df)); c[1].metric("Passed", passed)
        c[2].metric("Pass rate", f"{100 * passed // len(df)}%"); c[3].metric("Categories", df["Category"].nunique())
        summary = config.OUTPUT_DIR / "test_summary.md"
        l, r = st.columns([1, 2.2])
        if summary.exists():
            l.markdown(summary.read_text(encoding="utf-8"))
        r.dataframe(df, hide_index=True, use_container_width=True, height=560)

# ----------------------------------------------------------------------------- HR queue and audit
with tabs[5]:
    st.caption("What a person in HR would see. Simulated: nothing is sent anywhere. Handoffs and submitted requests "
               "carry the employee's ID because the employee chose to send them. Ordinary questions do not: the audit "
               "log and the workflow traces are stored with no employee ID or name.")
    for title, table, cols in [("Handoffs to HR", "handoffs", ["id", "created_at", "employee_id", "category", "summary", "urgency", "next_step", "status"]),
                               ("Requests prepared through HR Assist", "tickets", ["id", "created_at", "employee_id", "type", "fields", "status"]),
                               ("Audit log (latest 100 turns, stored without employee identity)", "audit_log", ["ts", "message", "route", "sources", "guardrail_events", "latency_ms", "model"])]:
        st.markdown(f"**{title}**")
        rows = db.rows(table, limit=100)
        if rows:
            st.dataframe(pd.DataFrame(rows)[cols], hide_index=True, use_container_width=True)
        else:
            st.caption("Nothing yet.")

# ----------------------------------------------------------------------------- settings
with tabs[6]:
    has_key = config.has_claude_credentials()
    st.markdown(f"**Model:** `{config.CLAUDE_MODEL}` for both calls. Router effort: {config.ROUTER_EFFORT}. Answer effort: {config.ANSWER_EFFORT}.")
    off = st.toggle("Offline mode (no Claude)", value=settings["offline"], disabled=not has_key,
                    help="Uses a rule-based stand-in instead of Claude. Retrieval, records and all guardrails still run.")
    cur = st.toggle("Search current documents only", value=settings["current_only"],
                    help="Turn off to show what happens without the status filter.")
    fix = st.toggle("Add the superseded and conflicting test documents to the search", value=settings["include_fixtures"],
                    help="For the 'outdated document' and 'conflicting documents' demo scenarios.")
    if (off, cur, fix) != (settings["offline"], settings["current_only"], settings["include_fixtures"]):
        save_settings(offline=off, current_only=cur, include_fixtures=fix)
        st.rerun()
    st.caption("These switches apply to the employee chat as well.")
    st.dataframe(pd.DataFrame([
        ("Chunks fetched by each search", config.CANDIDATES), ("Passages given to the model", config.TOP_K),
        ("Reciprocal rank fusion constant", config.RRF_K), ("Confidence threshold (cosine similarity)", config.MIN_DENSE_SIM),
        ("Embedding model", config.EMBED_MODEL), ("Conversation turns kept as context", config.HISTORY_TURNS),
    ], columns=["Setting (hr_assist/config.py)", "Value"]).astype(str), hide_index=True, use_container_width=True)

# ----------------------------------------------------------------------------- guide
with tabs[7]:
    path = config.ROOT / "docs" / "HOW_IT_WORKS.md"
    st.markdown(path.read_text(encoding="utf-8") if path.exists() else "The guide has not been written yet.")
