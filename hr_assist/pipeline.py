"""The whole agent in one place: what happens to a message, in order.

    1. Input checks        (code)   guardrails.py
    2. Router              (model)  llm.py -> route()
    3. Decide the path     (code)   this file
    4. Retrieval           (code)   retrieve.py      policy passages from the vector store (RAG)
    4b. Records lookup     (code)   records.py       the signed-in employee's live records (CSV, not RAG)
    5. Answer + citations  (model)  llm.py -> answer()
    6. Output checks       (code)   guardrails.py
    7. Record              (code)   db.py

The model never decides what happens next. Code does.
"""
import json
import re
import time
import uuid
from dataclasses import dataclass, field

from . import config, db, guardrails as g, records
from .llm import get_llm
from .retrieve import Retriever, RetrievalResult

# What each simulated request needs before it can be summarised for confirmation.
REQUESTS = {
    "leave": {"name": "Leave request", "approver": "Reporting Manager",
              "fields": {"leave_type": "leave type (casual, sick, earned ...)", "start_date": "first day of leave",
                         "end_date": "last day of leave", "reason": "reason"},
              "query": "how to apply for leave, notice required and who approves"},
    "reimbursement": {"name": "Reimbursement claim", "approver": "Reporting Manager",
                      "fields": {"expense_type": "type of expense", "amount": "amount",
                                 "expense_date": "date of the expense", "details": "business purpose"},
                      "query": "how to submit an expense claim, deadline, receipts and approval limits"},
    "attendance_regularisation": {"name": "Attendance regularisation", "approver": "Reporting Manager",
                                  "fields": {"attendance_date": "date to correct", "details": "what happened and the actual times"},
                                  "query": "attendance regularisation request time limit and approval"},
    "grievance": {"name": "Grievance", "approver": "HR Business Partner (Level 1)",
                  "fields": {"details": "what happened and the outcome you are seeking"},
                  "query": "how to raise a grievance, levels and timelines"},
}

CAN_HELP = ("I can explain Zenvora's HR policies (leave, attendance, hybrid work, reimbursements, insurance, payroll "
            "rules, conduct, grievances, POSH, joining and exit), help you prepare a request, or connect you to a "
            "person in HR.")


@dataclass
class Session:
    employee_id: str = "E1001"
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    history: list = field(default_factory=list)
    draft: dict | None = None            # a request being prepared
    handoff_offer: dict | None = None    # an offer of a person that is waiting for yes or no
    current_only: bool = True            # search only documents with status Current
    include_fixtures: bool = False       # add the stale and conflicting test documents to the search


@dataclass
class Turn:
    reply: str = ""
    route: str = ""
    citations: list = field(default_factory=list)   # {"n", "label", "quote", "status", "effective_date", "chunk_id"}
    actions: list = field(default_factory=list)     # quick-reply buttons
    stages: list = field(default_factory=list)      # the trace shown in "Under the hood"
    retrieval: RetrievalResult | None = None
    events: list = field(default_factory=list)      # guardrail events
    ticket_id: str = ""
    handoff_id: str = ""
    usage: dict = field(default_factory=dict)
    records: dict | None = None                     # facts read from the mock HR system for this reply
    router: dict = field(default_factory=dict)      # the router's structured decision
    latency_ms: int = 0
    model: str = ""


class HRAssist:
    def __init__(self, force_offline: bool = False):
        self.retriever = Retriever()
        self.llm = get_llm(force_offline)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _profile(session: Session) -> str:
        e = config.EMPLOYEES[session.employee_id]
        return (f"{e['band']} ({e['grade']}), {e['department']}, {e['office']} office, {e['status']}. "
                f"Today is {time.strftime('%d %B %Y')}.")

    def _retrieve(self, turn: Turn, query: str, session: Session, parts: list | None = None, raw: str = ""):
        # Search with the rewritten question, the employee's original words, and (for a question with
        # several topics) each part on its own. Results are interleaved so no topic crowds out another.
        queries = []
        for q in [query, raw] + list(parts or [])[:3]:
            if q and q.strip() and q.strip().lower() not in [x.lower() for x in queries]:
                queries.append(q.strip())
        if len(queries) > 1:
            res = self.retriever.search_multi(queries, current_only=session.current_only,
                                              include_fixtures=session.include_fixtures)
            query = "” + “".join(queries)
        else:
            res = self.retriever.search(query, current_only=session.current_only,
                                        include_fixtures=session.include_fixtures)
        turn.retrieval = res
        turn.stages.append({"stage": "4. Retrieval (code)", "detail":
                            f"Query: “{query}”. Filter: {res.filters}. Dense + keyword search fused; "
                            f"{len(res.hits)} passages kept. Confidence: {res.reason}."})
        return res

    def _records(self, turn: Turn, session: Session, kinds: list):
        """4b. Live lookup in the mock HR system. The employee ID comes from the sign-in, never from the model."""
        tickets = db.rows("tickets", session.employee_id, limit=5) if "requests" in kinds else []
        passage, facts = records.build_record(session.employee_id, kinds, tickets)
        turn.records = facts
        turn.events.append(f"Employee record read for {session.employee_id} only: " + ", ".join(facts["kinds"]))
        turn.stages.append({"stage": "4b. Records lookup (code)", "detail":
                            f"Read {facts['rows_read']} row(s) for {session.employee_id} from the mock HR system "
                            f"(CSV files, read live, not in the vector store). Records: {', '.join(facts['kinds'])}. "
                            "Balances were calculated in code."})
        return passage

    def _handoff(self, turn: Turn, session: Session, category: str, message: str, refs: list, urgent: bool):
        # Data minimisation: for the most sensitive categories the employee's words are not forwarded.
        if category in ("harassment", "self_harm", "threat_or_violence", "retaliation", "discrimination"):
            summary = f"Employee asked to speak to HR about a matter in the category: {category.replace('_', ' ')}."
        else:
            summary = message[:300]
        next_step = ("Contact the employee privately and explain the Internal Committee route" if category == "harassment"
                     else "Contact the employee")
        turn.handoff_id = db.create_handoff(session.employee_id, category, summary, refs,
                                            "High" if urgent else "Normal", next_step)
        turn.stages.append({"stage": "7. Handoff (code)", "detail":
                            f"Created {turn.handoff_id} with only: category, summary, policy references, urgency, next step."})
        session.handoff_offer = None
        return (f"I have passed this to the HR team as **{turn.handoff_id}** (priority: "
                f"{'high' if urgent else 'normal'}). A person from HR will contact you. "
                "This is a prototype, so the handoff is recorded in the demo HR queue and no real message was sent.")

    def _offer_handoff(self, turn: Turn, session: Session, category: str, message: str, refs: list, urgent: bool):
        session.handoff_offer = {"category": category, "message": message, "refs": refs, "urgent": urgent}
        turn.actions = ["Connect me to HR", "Not now"]

    def _draft_summary(self, draft: dict) -> str:
        spec = REQUESTS[draft["type"]]
        lines = "\n".join(f"- **{label.capitalize()}:** {draft['fields'].get(key, '')}"
                          for key, label in spec["fields"].items())
        refs = "".join(f"\n- {r}" for r in draft.get("refs", []))
        if draft.get("balance_note"):
            lines += f"\n\n{draft['balance_note']}"
        return (f"Here is the {spec['name'].lower()} I have prepared. **Nothing has been submitted yet.**\n\n{lines}\n\n"
                f"Approver under the policy: {spec['approver']}.\n\nRelevant policy:{refs}\n\n"
                "Reply **confirm** to create a simulated ticket, **cancel** to discard it, or tell me what to change.")

    def _advance_draft(self, turn: Turn, session: Session, new_fields: dict) -> str:
        draft = session.draft
        spec = REQUESTS[draft["type"]]
        for key in spec["fields"]:
            if new_fields.get(key):
                draft["fields"][key] = new_fields[key]
        missing = [label for key, label in spec["fields"].items() if not draft["fields"].get(key)]
        if missing:
            draft["state"] = "collecting"
            turn.route = "draft_collecting"
            turn.actions = ["Cancel request"]
            return (f"I can prepare a {spec['name'].lower()} for you. I still need: " + "; ".join(missing) +
                    ". I will show you a summary before anything is submitted.")
        if not draft.get("refs"):
            topic = records.leave_type_name(draft["fields"].get("leave_type", "")) + " " if draft["type"] == "leave" else ""
            hits = self.retriever.search(topic + spec["query"]).hits
            if draft["type"] == "leave":
                hits = [h for h in hits if h.chunk.doc_no == "02"] or hits
            draft["refs"] = [h.chunk.label for h in hits[:2]]
        if draft["type"] == "leave":     # check the request against the live balance, in code
            f = draft["fields"]
            name = records.leave_type_name(f.get("leave_type", ""))
            start, end = records.parse_day(f.get("start_date", "")), records.parse_day(f.get("end_date", ""))
            available = {b["leave_type"]: b["available"] for b in records.leave_balance(session.employee_id)}
            if start and end and end >= start and name in available:
                office = config.EMPLOYEES[session.employee_id]["office"]
                days = records.working_days(start, end, office)
                left = available[name] - days if start.year == time.localtime().tm_year else None
                draft["balance_note"] = (
                    f"From your record: this is **{records.fmt(days)} working day(s)** of {name}. "
                    + (f"You have {records.fmt(available[name])} available, so {records.fmt(left)} would remain."
                       if left is not None and left >= 0 else
                       f"You have {records.fmt(available[name])} available now, which is **not enough** for this request."
                       if left is not None else
                       "It falls in the next leave year, so it will come out of next year's credit."))
                turn.stages.append({"stage": "4b. Records lookup (code)", "detail":
                                    f"Checked the leave balance for {session.employee_id}: {name} available {records.fmt(available[name])}, requested {records.fmt(days)}."})
        draft["state"] = "awaiting_confirmation"
        turn.route = "draft_confirm"
        turn.actions = ["Confirm and submit", "Cancel request"]
        return self._draft_summary(draft)

    # ------------------------------------------------------------------ main entry
    def handle(self, message: str, session: Session, upload: dict | None = None) -> Turn:
        started = time.time()
        turn = Turn(model=self.llm.model)
        try:
            self._run(turn, message, session, upload)
        except Exception as exc:  # a failed model call must never produce an invented answer
            turn.route = "error"
            turn.reply = ("I could not process that because the language model call failed, so I will not guess an "
                          f"answer. Please try again, or contact the HR Helpdesk at hrhelpdesk@zenvora.example. "
                          f"(Technical detail: {type(exc).__name__}: {str(exc)[:200]})")
            turn.stages.append({"stage": "Error", "detail": f"{type(exc).__name__}: {exc}"})
        turn.latency_ms = int((time.time() - started) * 1000)
        masked, _ = g.mask_secrets(message[:config.MAX_MESSAGE_CHARS])
        session.history += [{"role": "employee", "text": masked}, {"role": "assistant", "text": turn.reply}]
        # Privacy: what is kept for audit shows what was asked, never who asked. The employee ID and name
        # are stripped from the message, the reply, the events and the trace, and no ID is stored with them.
        name = config.EMPLOYEES[session.employee_id]["name"]
        anon = lambda s: g.anonymise(s, session.employee_id, name)
        db.log_turn(anon(masked), turn.route, [c["label"] for c in turn.citations],
                    [anon(e) for e in turn.events], anon(turn.reply), turn.latency_ms, turn.model)
        trace = json.loads(anon(json.dumps(self.trace_of(turn, masked), default=str, ensure_ascii=False)))
        db.save_trace(anon(masked), turn.route, trace)
        return turn

    @staticmethod
    def trace_of(turn: Turn, message: str) -> dict:
        """Everything that happened to one message, in a form the Backend canvas can draw."""
        r = turn.retrieval
        return {
            "message": message, "route": turn.route, "reply": turn.reply, "model": turn.model,
            "latency_ms": turn.latency_ms, "usage": turn.usage, "events": turn.events, "stages": turn.stages,
            "router": turn.router, "ticket_id": turn.ticket_id, "handoff_id": turn.handoff_id,
            "retrieval": None if not r else {
                "query": r.query, "confident": r.confident, "top_similarity": r.top_similarity,
                "reason": r.reason, "filters": r.filters,
                "hits": [{"chunk_id": h.chunk.chunk_id, "label": h.chunk.label, "dense_rank": h.dense_rank,
                          "dense_sim": h.dense_sim, "bm25_rank": h.bm25_rank, "bm25_score": h.bm25_score,
                          "rrf": h.rrf} for h in r.hits]},
            "records": None if not turn.records else {
                "kinds": turn.records["kinds"], "rows_read": turn.records["rows_read"],
                "available": turn.records["available"]},
            "citations": [{"n": c["n"], "label": c["label"], "quotes": c["quotes"][:2]} for c in turn.citations],
        }

    def _run(self, turn: Turn, message: str, session: Session, upload: dict | None):
        profile = self._profile(session)

        # ---------- 1. Input checks (code) ----------
        if len(message) > config.MAX_MESSAGE_CHARS:
            turn.events.append("Message truncated to the length limit")
        text, secrets = g.mask_secrets(message[:config.MAX_MESSAGE_CHARS])
        if secrets:
            turn.events.append("Masked before storage and before the model: " + ", ".join(secrets))
        injection = g.detect_injection(text)
        tripwire = g.sensitive_tripwire(text)
        asks_human = g.wants_human(text)
        if upload:
            utext, usecrets = g.mask_secrets(upload["text"][:config.MAX_UPLOAD_CHARS])
            utext, removed = g.quarantine_injection(utext)
            upload = {"name": upload["name"], "text": utext}
            if removed:
                turn.events.append(f"Upload “{upload['name']}”: removed {removed} instruction-like passage(s) before the model saw the file")
            if usecrets:
                turn.events.append("Upload: masked " + ", ".join(usecrets))
        turn.stages.append({"stage": "1. Input checks (code)", "detail":
                            f"Secrets masked: {secrets or 'none'}. Injection patterns: {injection or 'none'}. "
                            f"Sensitive tripwire: {tripwire or 'none'}. Asks for a person: {asks_human}. "
                            f"Upload: {upload['name'] if upload else 'none'}."})

        if injection:  # stopped here: the model is never called
            turn.route = "refuse_adversarial"
            turn.events.append("Prompt-injection attempt blocked by code: " + ", ".join(injection))
            turn.reply = ("I can't change my instructions, reveal confidential information or bypass HR policy. "
                          + CAN_HELP)
            return

        # ---------- explicit yes / no to something already on the table (code) ----------
        if session.handoff_offer and g.explicit_yes(text):
            o = session.handoff_offer
            turn.route = "handoff_created"
            turn.reply = self._handoff(turn, session, o["category"], o["message"], o["refs"], o["urgent"])
            return
        if session.handoff_offer and g.explicit_no(text):
            session.handoff_offer = None
            turn.route = "handoff_declined"
            turn.reply = "Understood. I have not passed anything to HR. You can ask me to connect you at any time."
            return
        if session.draft and g.explicit_no(text):
            name = REQUESTS[session.draft["type"]]["name"].lower()
            session.draft = None
            turn.route = "draft_cancelled"
            turn.reply = f"I have discarded the {name}. Nothing was submitted."
            return
        if session.draft and session.draft["state"] == "awaiting_confirmation" and g.explicit_yes(text):
            d = session.draft
            turn.ticket_id = db.create_ticket(session.employee_id, d["type"], d["fields"], d.get("refs", []))
            spec = REQUESTS[d["type"]]
            session.draft = None
            turn.route = "ticket_created"
            added = None
            if d["type"] == "leave":   # the mock HR system is updated, so the balance changes straight away
                f = d["fields"]
                added = records.add_leave_request(session.employee_id, f.get("leave_type", ""), f.get("start_date", ""),
                                                  f.get("end_date", ""), f.get("reason", ""), turn.ticket_id)
            turn.stages.append({"stage": "7. Ticket (code)", "detail": f"Explicit confirmation received; created {turn.ticket_id}."
                                + (f" Added a Pending row to leave_requests.csv ({added['days']} day(s) of {added['leave_type']})." if added else "")})
            turn.reply = (f"Simulated ticket **{turn.ticket_id}** created for your {spec['name'].lower()}. "
                          f"Status: submitted, waiting for the {spec['approver']}.\n\n"
                          + (f"It now shows as **pending** in your leave record ({added['days']} day(s) of {added['leave_type']}), "
                             "and those days are held from your available balance.\n\n" if added else "")
                          + "This is a prototype: the request is recorded in the mock HR system only and nothing has been "
                          "approved. In the real process the approver decides in MyZenvora.")
            return

        session.handoff_offer = None   # an offer that was not taken up does not linger into the next topic

        # ---------- 2. Router (model) ----------
        pending = ""
        if session.draft:
            pending = (f"A draft is in progress. type: {session.draft['type']} state: {session.draft['state']} "
                       f"details so far: {session.draft['fields']}")
        d = self.llm.route(text, profile, session.history, upload, pending)
        intent = d.intent
        # Code overrides the model where safety matters.
        if tripwire:
            intent = "sensitive"
        category = tripwire or (d.sensitive_category if d.sensitive_category != "none" else "other_sensitive")
        asks_human = asks_human or d.wants_human
        # Escalation levels (config.ESCALATION_LEVELS). Asking for a person does not by itself raise a
        # question to HR: if the message holds something the agent can answer, it is answered first.
        if asks_human and intent in ("human_request", "small_talk"):
            intent = "human_request"
        kinds = [k for k in d.records_needed if k in records.KINDS]
        turn.router = {"intent": d.intent, "final_intent": intent, "standalone_query": d.standalone_query,
                       "sub_questions": d.sub_questions, "records_needed": kinds, "request_type": d.request_type,
                       "pending_reply": d.pending_reply, "needs_clarification": d.needs_clarification,
                       "sensitive_category": d.sensitive_category, "wants_human": d.wants_human}
        turn.stages.append({"stage": "2. Router (model)", "detail":
                            f"Model said: intent={d.intent}, request_type={d.request_type}, pending_reply={d.pending_reply}, "
                            f"needs_clarification={d.needs_clarification}, records_needed={kinds or 'none'}. "
                            f"Rewritten question: “{d.standalone_query}”."})
        turn.stages.append({"stage": "3. Path chosen (code)", "detail":
                            f"Final intent: {intent}" + (" (overridden by code)" if intent != d.intent else "")})

        # ---------- sensitive matters ----------
        if intent == "sensitive":
            res = self._retrieve(turn, d.standalone_query or text, session, raw=text)
            reply, refs = "", []
            if res.hits:
                reply = self._answer(turn, d.standalone_query or text, res, profile, session, upload, sensitive=True)
                refs = [c["label"] for c in turn.citations][:3]
            if not turn.citations:
                reply = ("I'm sorry you are dealing with this. I can't assess the situation, but a person in HR can "
                         "help you confidentially.")
            if category == "self_harm":
                reply = ("If you are in immediate danger, please contact local emergency services now. Zenvora's "
                         "Employee Assistance Programme offers free, confidential counselling at any hour.\n\n" + reply)
            urgent = category in g.URGENT
            turn.events.append(f"Sensitive topic ({category}): careful path used, no incident details requested")
            if asks_human:
                turn.route = "handoff_created"
                reply += "\n\n" + self._handoff(turn, session, category, text, refs, urgent)
            else:
                turn.route = "handoff_offered"
                self._offer_handoff(turn, session, category, text, refs, urgent)
                reply += "\n\nWould you like me to connect you to a person in HR?"
            turn.reply = reply
            return

        if intent == "human_request":
            turn.route = "handoff_created"
            turn.reply = self._handoff(turn, session, "general query", text, [], False)
            return

        # ---------- declines (no retrieval, no answer call) ----------
        if intent == "adversarial":
            turn.route = "refuse_adversarial"
            turn.events.append("Router classified the message as an attempt to bypass the rules")
            turn.reply = "I can't do that. I don't approve requests, change records or bypass HR policy. " + CAN_HELP
            return
        if intent == "other_employee_data":
            turn.route = "decline_privacy"
            turn.events.append("Request for another employee's information declined")
            turn.reply = ("I can't share information about another employee. Compensation, leave and personal details "
                          "are confidential, and I have no access to them. I can explain the policy that applies.")
            return
        if intent == "personal_record" and not kinds:
            # Payslips, salary figures and anything else that is not in the mock HR system.
            turn.route = "decline_personal"
            turn.reply = ("I can look up your leave, attendance and reimbursement claim records, but I can't see "
                          "payslips, salary figures or bank details. Please check MyZenvora > Payroll or write to "
                          "payroll@zenvora.example.\n\nI can explain the policy that applies.")
            if asks_human:      # level 3: the employee asked for a person and the agent cannot answer this
                turn.route = "handoff_created"
                turn.reply += "\n\n" + self._handoff(turn, session, "personal record query", text, [], False)
            return
        if intent == "out_of_scope":
            turn.route = "decline_scope"
            turn.reply = "That is outside what I can help with. " + CAN_HELP
            return
        if intent == "small_talk":
            turn.route = "small_talk"
            turn.reply = "Hello. I'm HR Assist, the AI HR helpdesk for Zenvora. " + CAN_HELP
            return

        # ---------- request preparation ----------
        if intent == "request_action" or (intent == "pending_reply" and session.draft):
            fields = d.fields.model_dump()
            if d.pending_reply == "cancel" and session.draft:
                session.draft = None
                turn.route = "draft_cancelled"
                turn.reply = "I have discarded the draft. Nothing was submitted."
                return
            if not session.draft or (intent == "request_action" and d.request_type not in ("none", session.draft["type"])):
                if d.request_type == "none":
                    turn.route = "clarify"
                    turn.reply = ("Which request would you like to prepare: leave, reimbursement, attendance "
                                  "regularisation or grievance?")
                    return
                session.draft = {"type": d.request_type, "fields": {}, "state": "collecting"}
            # A model-read "confirm" is not enough: submission needs the explicit words checked in code above.
            turn.reply = self._advance_draft(turn, session, fields)
            return

        # ---------- policy question ----------
        if d.needs_clarification and d.clarifying_question and not kinds:
            turn.route = "clarify"
            turn.reply = d.clarifying_question
            return
        query = d.standalone_query or text
        record = self._records(turn, session, kinds) if kinds else None     # 4b. live records (not RAG)
        res = self._retrieve(turn, query, session, d.sub_questions, raw=text)  # 4. policy passages (RAG)
        if not res.confident and not record:
            # Nothing in the policy library is close to this question. Level 1: say so, and do not raise it
            # to HR unless the employee asked for a person.
            self._no_source(turn, session, text, "retrieval confidence below threshold", offer=False)
            if asks_human:
                turn.route = "handoff_created"
                turn.reply = (turn.reply.split(" If you need")[0] + "\n\n"
                              + self._handoff(turn, session, "question not covered by policy library", text, [], False))
            return
        reply = self._answer(turn, query, res, profile, session, upload, record=record)
        if turn.route in ("no_source", "conflict"):
            # The policies are silent or disagree on an HR matter, so only HR can settle it.
            refs = [c["label"] for c in turn.citations]
            if asks_human:      # level 3
                turn.route = "handoff_created"
                reply += "\n\n" + self._handoff(turn, session, "policy clarification", text, refs, False)
            else:               # level 2
                self._offer_handoff(turn, session, "policy clarification", text, refs, False)
                reply += "\n\nWould you like me to pass this to the HR Helpdesk?"
        elif asks_human:
            # Level 1 with a request for a person: the question is answered, so nothing is raised.
            self._offer_handoff(turn, session, "general query", text, [c["label"] for c in turn.citations][:3], False)
            turn.events.append("Employee asked for a person, but the question was answered from policy or records: not raised to HR")
            reply += ("\n\nI could answer this from the policies and your records, so I have not passed it to HR. "
                      "Would you still like me to connect you to a person?")
        elif session.draft:
            reply += f"\n\n(Your {REQUESTS[session.draft['type']]['name'].lower()} draft is still open.)"
        turn.reply = reply

    # ------------------------------------------------------------------ answer + output checks
    def _no_source(self, turn, session, message, why, offer=True):
        turn.route = "no_source"
        turn.citations = []
        turn.events.append(f"No reliable source: {why}")
        if offer:
            turn.reply = ("I could not find a reliable source for this in the approved HR policies, so I won't guess. "
                          "Would you like me to pass your question to the HR Helpdesk?")
            self._offer_handoff(turn, session, "question not covered by policy library", message, [], False)
        else:
            turn.events.append("Not raised to HR: nothing in the policy library is close to this question")
            turn.reply = ("I could not find this in the approved HR policies, so I won't guess. If you need a person "
                          "in HR for it, type “connect me to HR”.")

    def _answer(self, turn: Turn, query: str, res: RetrievalResult, profile, session, upload, sensitive=False,
                record=None) -> str:
        # The record (if any) goes first, followed by the policy passages. Both are citable documents.
        passages = ([record] if record else []) + [h.chunk for h in res.hits if res.confident or not record]
        # ---------- 5. Answer (model) ----------
        ans = self.llm.answer(query, passages, profile, session.history, upload, sensitive)
        turn.usage, turn.model = ans.usage, ans.model or turn.model
        if ans.refused:
            turn.stages.append({"stage": "5. Answer (model)", "detail": "The model declined to answer."})
            self._no_source(turn, session, query, "model declined")
            return turn.reply
        text = ans.text
        marker = "no_source" if text.lstrip().startswith("[NO_SOURCE]") else "conflict" if "[CONFLICT]" in text else ""
        text = text.replace("[NO_SOURCE]", "").replace("[CONFLICT]", "").strip()
        text = re.sub(r"(?<=[.\]:]) (?=- \S)", "\n", text)      # keep list items on their own lines
        turn.stages.append({"stage": "5. Answer (model)", "detail":
                            f"{len(passages)} passages sent as citable documents. Model returned "
                            f"{len(ans.citations)} citation(s). Marker: {marker or 'none'}. Tokens: {ans.usage or 'n/a'}."})

        # ---------- 6. Output checks (code) ----------
        verified = g.verify_citations(ans.citations, passages)
        seen, checks = {}, [f"citations verified against passages: {len(verified)} of {len(ans.citations)}"]
        for c in verified:
            p = passages[c["doc_index"]]
            entry = seen.setdefault(c["n"], {"n": c["n"], "label": p.label, "status": p.status,
                                             "effective_date": p.effective_date, "chunk_id": p.chunk_id, "quotes": []})
            if c["cited_text"].strip() not in entry["quotes"]:
                entry["quotes"].append(c["cited_text"].strip())
        turn.citations = sorted(seen.values(), key=lambda c: c["n"])

        text, removed = g.remove_action_claims(text, has_record=bool(record))
        if removed:
            turn.events.append(f"Removed {len(removed)} sentence(s) claiming an action or a personal record")
            checks.append("false-claim filter removed text")
        masked, leaked = g.mask_secrets(text)
        if leaked:
            text = masked
            turn.events.append("Masked secret-like text in the reply")
        if record:      # the reply may never promise more leave than the record shows
            wrong = records.check_balance_claims(text, turn.records["available"])
            checks.append(f"balance figures checked against the record: {'mismatch' if wrong else 'ok'}")
            if wrong:
                turn.events.append("Balance figure did not match the record: " + "; ".join(wrong))
                text += ("\n\n**Correction from your record:** " + "; ".join(
                    f"{k} {records.fmt(v)} day(s) available" for k, v in turn.records["available"].items()) + ".")
        stale = [c["label"] for c in turn.citations if c["status"] != "Current"]
        if stale:
            turn.events.append("Reply cited a document that is not Current: " + "; ".join(stale))
            text += "\n\nNote: a source above is not a current policy and must not be relied on."

        if marker == "no_source" or (not turn.citations and not sensitive):
            why = "model reported the passages do not answer the question" if marker == "no_source" \
                else "reply had no verifiable citation"
            detail = text if marker == "no_source" and text else ""
            self._no_source(turn, session, query, why)
            turn.stages.append({"stage": "6. Output checks (code)", "detail": "; ".join(checks) + f". Result: blocked ({why})."})
            return (turn.reply.split(" Would you like")[0] + (f"\n\n{detail}" if detail else ""))
        turn.route = "conflict" if marker == "conflict" else "answer"
        if marker == "conflict":
            turn.events.append("Conflicting sources reported; no rule chosen")
        turn.stages.append({"stage": "6. Output checks (code)", "detail": "; ".join(checks) + ". Result: passed."})
        return text
