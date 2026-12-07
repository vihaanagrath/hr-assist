"""The employee's view: a simple HR helpdesk chat, with the employee's own leave at a glance."""
from datetime import date, datetime

import streamlit as st

from hr_assist import config, db, guardrails, records
from hr_assist.pipeline import Session
from hr_assist.uploads import extract_text
from ui.common import get_agent, load_settings, message_allowed

st.markdown("""<style>
.block-container {max-width: 880px; padding-top: 3.6rem; padding-bottom: 6rem;}
[data-testid="stSidebar"] {border-right: 1px solid #e5e9f2;}
.brand {font-size: 1.25rem; font-weight: 700; letter-spacing: -.01em;} .brand span {color: #1d4ed8;}
.who {font-weight: 650; font-size: 1.02rem;} .dim {color: #64748b; font-size: .84rem; line-height: 1.45;}
.pill {display: inline-block; font-size: .72rem; font-weight: 600; padding: 2px 9px; border-radius: 99px;
       background: #e8f0fe; color: #1d4ed8; margin-top: 6px;}
.pill.amber {background: #fef3c7; color: #92400e;}
.lv {margin: 9px 0 0;} .lv .row {display: flex; justify-content: space-between; font-size: .86rem;}
.lv .row b {font-weight: 650;} .bar {height: 5px; border-radius: 9px; background: #e5e9f2; margin-top: 4px; overflow: hidden;}
.bar i {display: block; height: 100%; background: #1d4ed8; border-radius: 9px;}
.hol {display: flex; justify-content: space-between; font-size: .84rem; padding: 3px 0;} .hol span:last-child {color: #64748b;}
.hello {font-size: 1.7rem; font-weight: 700; letter-spacing: -.02em; margin-bottom: .1rem;}
.meta {color: #64748b; font-size: .78rem; margin-top: -.3rem;}
.src {font-size: .86rem; margin-bottom: .1rem;} .quote {color: #64748b; font-size: .8rem; border-left: 3px solid #dbe3f0; padding-left: 9px; margin: 3px 0 9px;}
</style>""", unsafe_allow_html=True)

SUGGESTIONS = [
    (":material/event_available:", "My leave balance", "How many leaves do I have left?"),
    (":material/calendar_month:", "Plan my leave", "Help me plan my remaining leave before the year ends."),
    (":material/edit_calendar:", "Apply for leave", "I want to apply for leave."),
    (":material/schedule:", "My attendance", "How has my attendance been this month? Any late marks or missing check-outs?"),
    (":material/receipt_long:", "My claims", "What is the status of my reimbursement claims?"),
    (":material/home_work:", "Work from home rules", "How many days can I work from home each week?"),
]


def reset(employee_id=None):
    st.session_state.session = Session(employee_id=employee_id or st.session_state.get("employee_id", "E1001"))
    st.session_state.messages = []


if "session" not in st.session_state:
    st.session_state.employee_id = "E1001"
    reset()

settings = load_settings()
agent = get_agent(settings["offline"], config.kb_fingerprint())
session: Session = st.session_state.session
session.current_only, session.include_fixtures = settings["current_only"], settings["include_fixtures"]
emp_id = st.session_state.employee_id
me, rec = config.EMPLOYEES[emp_id], records.employee(emp_id)

# ----------------------------------------------------------------------------- sidebar: who I am, my leave
with st.sidebar:
    st.markdown("<div class='brand'>My<span>Zenvora</span></div><div class='dim'>HR Assist</div>", unsafe_allow_html=True)
    with st.container(border=True):
        probation = rec.get("employment_status") != "Confirmed"
        st.markdown(
            f"<div class='who'>{me['name']}</div>"
            f"<div class='dim'>{emp_id} · {me['grade']}, {me['department']}<br>{me['office']} office · "
            f"Reports to {rec.get('reporting_manager', '-')}</div>"
            f"<span class='pill {'amber' if probation else ''}'>{rec.get('employment_status', '')}</span>",
            unsafe_allow_html=True)

    with st.container(border=True):
        st.markdown("**My leave**")
        rows = ""
        for b in records.leave_balance(emp_id):
            total = b["opening"] + b["credited"]
            pct = 0 if not total else max(0, min(100, 100 * b["available"] / total))
            rows += (f"<div class='lv'><div class='row'><span>{b['leave_type']}</span>"
                     f"<span><b>{records.fmt(b['available'])}</b> of {records.fmt(total)}</span></div>"
                     f"<div class='bar'><i style='width:{pct}%'></i></div></div>")
        st.markdown(rows, unsafe_allow_html=True)
        pending = [r for r in records.leave_requests(emp_id) if r["status"] == "Pending"]
        if pending:
            st.caption(f"{len(pending)} leave request(s) pending approval")

    with st.container(border=True):
        st.markdown("**Upcoming holidays**")
        st.markdown("".join(f"<div class='hol'><span>{h['holiday']}</span><span>{records.nice(h['date'])[:-5]}</span></div>"
                            for h in records.holidays(me["office"], date.today(), 3)), unsafe_allow_html=True)

    if st.button("New conversation", icon=":material/add_comment:", use_container_width=True):
        reset()
        st.rerun()

    st.divider()
    labels = {k: f"{v['name']} ({'HR' if v['role'] == 'hr' else v['status'].split(' (')[0]})" for k, v in config.EMPLOYEES.items()}
    chosen = st.selectbox("Demo sign-in", list(labels), format_func=labels.get, index=list(labels).index(emp_id),
                          help="There is no real login in this prototype. Pick a fictional employee to see the chat from their side.")
    if chosen != emp_id:
        st.session_state.employee_id = chosen
        reset(chosen)
        st.rerun()
    if settings["offline"]:
        st.caption(":orange[Offline mode: the language model is switched off.]")


# ----------------------------------------------------------------------------- sending a message
def send(text: str, uploaded=None):
    upload = None
    if uploaded is not None:
        try:
            upload = {"name": uploaded.name, "text": extract_text(uploaded.name, uploaded.getvalue())}
        except Exception as exc:
            st.session_state.messages.append({"role": "assistant", "plain": f"I could not read that file. {exc}"})
            return
    shown, _ = guardrails.mask_secrets(text)
    st.session_state.messages.append({"role": "user", "plain": shown, "file": uploaded.name if uploaded else None})
    if not message_allowed():
        st.session_state.messages.append({"role": "assistant", "plain": "This demo allows a limited number of messages per visit, and you have reached it. Thank you for trying HR Assist."})
        return
    with st.spinner("Looking that up..."):
        turn = agent.handle(text or "Please look at the attached file.", session, upload)
    st.session_state.messages.append({"role": "assistant", "turn": turn})


def show_turn(turn, is_last: bool, key: str):
    st.markdown(turn.reply)
    if turn.ticket_id:
        st.success(f"Request {turn.ticket_id} recorded. Waiting for approval.", icon=":material/task_alt:")
    if turn.handoff_id:
        st.info(f"Passed to the HR team as {turn.handoff_id}.", icon=":material/support_agent:")
    if turn.citations:
        n_rec = sum(1 for c in turn.citations if c["chunk_id"].startswith("REC"))
        n_pol = len(turn.citations) - n_rec
        parts = ([f"{n_pol} policy section{'s' if n_pol != 1 else ''}"] if n_pol else []) + (["your record"] if n_rec else [])
        with st.expander("Sources: " + " and ".join(parts)):
            for c in turn.citations:
                icon = ":material/person:" if c["chunk_id"].startswith("REC") else ":material/description:"
                st.markdown(f"<div class='src'><b>[{c['n']}]</b> {c['label']}</div>", unsafe_allow_html=True)
                for q in c["quotes"][:2]:
                    st.markdown(f"<div class='quote'>{q.strip()[:320]}</div>", unsafe_allow_html=True)
    if is_last and turn.actions:
        cols = st.columns(len(turn.actions) + 2)
        for i, label in enumerate(turn.actions):
            if cols[i].button(label, key=f"{key}-a{i}", type="primary" if i == 0 else "secondary"):
                send({"Confirm and submit": "confirm", "Cancel request": "cancel", "Connect me to HR": "yes",
                      "Not now": "no"}.get(label, label))
                st.rerun()


# ----------------------------------------------------------------------------- main: the conversation
top = st.columns([5, 1.25])
with top[1]:
    st.page_link("ui/backend.py", label="Backend", icon=":material/account_tree:", help="See how HR Assist works behind the scenes")
hour = datetime.now().hour
greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
if not st.session_state.messages:
    top[0].markdown(f"<div class='hello'>{greeting}, {me['name'].split()[0]}</div>", unsafe_allow_html=True)
    st.markdown("<div class='dim' style='font-size:.98rem'>Ask about HR policies, check your leave and attendance, "
                "or get help preparing a request. Answers come from Zenvora's approved policies and your own records.</div>",
                unsafe_allow_html=True)
    st.write("")
    cols = st.columns(3)
    for i, (icon, label, question) in enumerate(SUGGESTIONS):
        if cols[i % 3].button(label, icon=icon, key=f"s{i}", use_container_width=True):
            send(question)
            st.rerun()
else:
    top[0].markdown("<div class='brand' style='font-size:1.15rem'>HR Assist</div>", unsafe_allow_html=True)

last = len(st.session_state.messages) - 1
for i, m in enumerate(st.session_state.messages):
    with st.chat_message(m["role"], avatar=":material/person:" if m["role"] == "user" else ":material/support_agent:"):
        if "turn" in m:
            show_turn(m["turn"], i == last, f"m{i}")
        else:
            st.markdown(m["plain"])
            if m.get("file"):
                st.caption(f"Attached: {m['file']}")

prompt = st.chat_input("Ask HR Assist, or attach a file", accept_file=True, file_type=["pdf", "docx", "txt", "md", "csv"])
if prompt:
    files = getattr(prompt, "files", None) or []
    send(getattr(prompt, "text", "") or "", files[0] if files else None)
    st.rerun()

st.caption("HR Assist is an AI assistant. It explains policy and prepares requests; approvals are made by your "
           "manager or HR. Prototype with fictional data.")
