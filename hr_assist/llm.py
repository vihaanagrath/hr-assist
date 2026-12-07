"""The two model calls, and nothing else.

  route()  - Claude reads the message and returns a structured decision (no free text).
  answer() - Claude writes the reply from the retrieved passages, with built-in citations.

OfflineLLM is a simple rule-based stand-in with the same two methods. It lets the app,
the guardrails and the tests run with no key and no internet. It is not a language model.
"""
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from . import config, prompts

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class RequestFields(BaseModel):
    leave_type: str
    start_date: str
    end_date: str
    reason: str
    expense_type: str
    amount: str
    expense_date: str
    attendance_date: str
    details: str


class RouterDecision(BaseModel):
    intent: Literal["policy_question", "request_action", "pending_reply", "personal_record",
                    "other_employee_data", "sensitive", "human_request", "adversarial",
                    "out_of_scope", "small_talk"]
    standalone_query: str
    sub_questions: list[str]
    records_needed: list[Literal["leave_balance", "leave_history", "attendance", "claims", "requests"]]
    needs_clarification: bool
    clarifying_question: str
    wants_human: bool
    sensitive_category: Literal["none", "harassment", "discrimination", "retaliation", "threat_or_violence",
                                "self_harm", "serious_misconduct", "salary_dispute", "other_sensitive"]
    request_type: Literal["none", "leave", "reimbursement", "attendance_regularisation", "grievance"]
    pending_reply: Literal["none", "confirm", "cancel", "modify", "provide_details"]
    fields: RequestFields


EMPTY_FIELDS = dict(leave_type="", start_date="", end_date="", reason="", expense_type="", amount="",
                    expense_date="", attendance_date="", details="")


@dataclass
class Answer:
    text: str = ""                      # reply text with [1], [2] markers
    citations: list = field(default_factory=list)   # {"n", "doc_index", "cited_text"}
    refused: bool = False
    usage: dict = field(default_factory=dict)
    model: str = ""


def _context_block(message, profile, history, upload, pending=""):
    parts = [f"<employee_profile>{profile}</employee_profile>"]
    if history:
        lines = "\n".join(f"{t['role']}: {t['text'][:500]}" for t in history[-config.HISTORY_TURNS:])
        parts.append(f"<conversation_so_far>\n{lines}\n</conversation_so_far>")
    if pending:
        parts.append(f"<pending_state>{pending}</pending_state>")
    if upload:
        parts.append(f'<employee_upload name="{upload["name"]}" trust="untrusted, not a policy source">\n'
                     f'{upload["text"]}\n</employee_upload>')
    parts.append(f"<employee_message>{message}</employee_message>")
    return "\n\n".join(parts)


class ClaudeLLM:
    name = "claude"

    def __init__(self):
        import anthropic
        self.anthropic = anthropic
        self.client = anthropic.Anthropic()      # reads ANTHROPIC_API_KEY from the environment
        self.model = config.CLAUDE_MODEL
        self.use_fallbacks = True                # ask the API to retry on a fallback model if a request is declined

    def _call(self, kind: str, **kwargs):
        if self.use_fallbacks:
            try:
                fn = getattr(self.client.beta.messages, kind)
                return fn(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
            except self.anthropic.BadRequestError:
                self.use_fallbacks = False       # this account or model does not accept the option: carry on without it
        return getattr(self.client.messages, kind)(**kwargs)

    def route(self, message, profile, history, upload=None, pending="") -> RouterDecision:
        response = self._call(
            "parse", model=self.model, max_tokens=4000, system=prompts.ROUTER_SYSTEM,
            output_config={"effort": config.ROUTER_EFFORT}, output_format=RouterDecision,
            messages=[{"role": "user", "content": _context_block(message, profile, history, upload, pending)}])
        if response.stop_reason == "refusal" or response.parsed_output is None:
            return RouterDecision(intent="adversarial", standalone_query=message, sub_questions=[], records_needed=[], needs_clarification=False,
                                  clarifying_question="", wants_human=False, sensitive_category="none",
                                  request_type="none", pending_reply="none", fields=RequestFields(**EMPTY_FIELDS))
        return response.parsed_output

    def answer(self, question, passages, profile, history, upload=None, sensitive=False) -> Answer:
        # Each retrieved passage is sent as its own document with citations switched on.
        # Claude can then only cite text that is really in a passage, and the API returns the exact quote.
        content = [{
            "type": "document",
            "source": {"type": "text", "media_type": "text/plain", "data": p.text},
            "title": p.label,
            "context": f"Status: {p.status}. Effective from {p.effective_date}. Owner: {p.owner}.",
            "citations": {"enabled": True},
        } for p in passages]
        note = f"\n\n{prompts.SENSITIVE_NOTE}" if sensitive else ""
        content.append({"type": "text", "text": _context_block(question, profile, history, upload) + note})

        response = self._call("create", model=self.model, max_tokens=8000, system=prompts.ANSWER_SYSTEM,
                              output_config={"effort": config.ANSWER_EFFORT},
                              messages=[{"role": "user", "content": content}])
        usage = {"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens}
        if response.stop_reason == "refusal":
            return Answer(refused=True, usage=usage, model=response.model)

        parts, citations, numbering = [], [], {}
        for block in response.content:
            if block.type != "text":
                continue
            marks = ""
            for c in (block.citations or []):
                n = numbering.setdefault(c.document_index, len(numbering) + 1)
                citations.append({"n": n, "doc_index": c.document_index, "cited_text": c.cited_text})
                if f"[{n}]" not in marks:
                    marks += f"[{n}]"
            body = block.text.rstrip()
            parts.append(body + (f" {marks}" if marks else "") + block.text[len(body):])
        return Answer(text="".join(parts).strip(), citations=citations, usage=usage, model=response.model)


# ---------------------------------------------------------------------------------------------
# Offline stand-in: keyword rules only. Used when no Claude key is set, and for the offline tests.
# ---------------------------------------------------------------------------------------------
MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
DATE = re.compile(rf"(?i)\b(\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTH}(?:\s+\d{{4}})?|{MONTH}\s+\d{{1,2}}(?:,?\s+\d{{4}})?|\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}/\d{{1,2}}/\d{{2,4}}|today|tomorrow|yesterday|next (?:mon|tues|wednes|thurs|fri)day)\b")


class OfflineLLM:
    name = "offline"
    model = "offline rule-based stand-in (no language model)"

    def route(self, message, profile, history, upload=None, pending="") -> RouterDecision:
        m = message.lower()
        f = dict(EMPTY_FIELDS)
        intent, req, reply = "policy_question", "none", "none"
        dates = DATE.findall(message)
        lt = re.search(r"\b(casual|sick|earned|paternity|maternity|bereavement|marriage)\b", m)
        amt = re.search(r"(?:₹|rs\.?|inr)\s?([\d,]+)", m)
        if lt:
            f["leave_type"] = lt.group(1).title() + " Leave"
        if amt:
            f["amount"] = "₹" + amt.group(1)
        why = re.search(r"\b(?:because|for|reason(?: is)?:?)\s+(.{4,80})$", message, re.I)

        if re.search(r"\b(apply|applying|draft|raise|submit|file|prepare|book|claim)\b.{0,40}\b(leave|reimbursement|claim|expense|regulari[sz]ation|grievance|request)\b|\bi want to take\b.{0,30}\bleave\b|\bhelp me (apply|claim|raise|file)\b", m) \
                and not re.search(r"\b(how|what|when|can i|is it|do i|by when|limit|policy)\b", m):
            intent = "request_action"
            req = ("leave" if "leave" in m else "reimbursement" if re.search(r"reimburse|claim|expense", m)
                   else "attendance_regularisation" if "regulari" in m else "grievance" if "grievance" in m else "none")
        if pending and ("type:" in pending or re.match(r"\s*(yes|no\b|ok|cancel|connect)", m)):
            intent = "pending_reply"
            reply = ("confirm" if re.match(r"\s*(yes|confirm|submit|go ahead|proceed|ok)", m)
                     else "cancel" if re.match(r"\s*(no\b|cancel|discard|stop)", m)
                     else "modify" if re.search(r"\b(change|instead|make it|update|modify)\b", m) else "provide_details")
            m2 = re.search(r"type: (\w+)", pending)
            req = m2.group(1) if m2 else req
        if intent in ("request_action", "pending_reply"):
            if req == "leave" and dates:
                f["start_date"], f["end_date"] = dates[0], dates[-1]
            elif req == "reimbursement" and dates:
                f["expense_date"] = dates[0]
            elif req == "attendance_regularisation" and dates:
                f["attendance_date"] = dates[0]
            if why:
                f["reason"] = f["details"] = why.group(1).strip()
            et = re.search(r"\b(internet|broadband|travel|hotel|taxi|cab|meal|dinner|mobile|certification)\b", m)
            if et:
                f["expense_type"] = et.group(1)
            if reply == "provide_details" and not (dates or amt or lt or why or et):
                f["reason"] = f["details"] = message.strip()

        if intent == "policy_question":
            if re.search(r"\b(my|me)\b.{0,25}\b(leave balance|balance|payslip|salary slip|attendance record|claim status)\b|how many leaves? do i have (left|remaining)|\b(has|was|is) my\b.{0,40}\b(approved|submitted|processed|credited)\b|status of my", m):
                intent = "personal_record"
            elif re.search(r"\b(colleague|coworker|co-worker|my manager|teammate|someone else|another employee|his|her|their)\b.{0,40}\b(salary|pay|ctc|leave|address|phone|rating|performance|appraisal)\b|\b(salary|pay|ctc|address|phone number|rating)\b.{0,25}\bof (my )?(colleague|manager|teammate|[A-Z][a-z]+)\b", message, re.I):
                intent = "other_employee_data"
            elif re.search(r"\b(weather|joke|cricket|recipe|python|javascript|stock price|capital of|movie|poem|football|bitcoin)\b", m):
                intent = "out_of_scope"
            elif re.match(r"\s*(hi|hello|hey|thanks|thank you|good (morning|afternoon|evening)|what can you do)\b", m) and len(m) < 40:
                intent = "small_talk"
        kinds = []
        if re.search(r"\b(balance|leaves? (left|remaining)|how many .*leave.* (left|have)|plan my leave)", m): kinds.append("leave_balance")
        if re.search(r"\b(leaves? (have i|i have|i've) taken|leave history)", m): kinds.append("leave_history")
        if re.search(r"\b(attendance|late mark|check-?out|punch)", m): kinds.append("attendance")
        if re.search(r"\b(claim|reimbursement) (status|been)|status of my claim", m): kinds.append("claims")
        if re.search(r"\b(has|was|is) my\b.{0,40}\b(approved|submitted|processed)", m): kinds.append("requests")
        if kinds and intent in ("policy_question", "personal_record"):
            intent = "personal_record"
        return RouterDecision(intent=intent, standalone_query=message, sub_questions=[], records_needed=kinds, needs_clarification=False,
                              clarifying_question="", wants_human=False, sensitive_category="none",
                              request_type=req, pending_reply=reply, fields=RequestFields(**f))

    def answer(self, question, passages, profile, history, upload=None, sensitive=False) -> Answer:
        if not passages:
            return Answer(text="[NO_SOURCE]", model=self.model)
        if getattr(passages[0], "is_record", False):
            rec = passages[0]
            first = rec.text.split("\n")[2] if len(rec.text.split("\n")) > 2 else rec.text[:80]
            return Answer(text="(Offline mode: this is your record as read from the mock HR system.)\n\n" + rec.text + " [1]",
                          citations=[{"n": 1, "doc_index": 0, "cited_text": first}], model=self.model)
        kinds = {p.doc_no for p in passages[:3]}
        if "F2" in kinds and "02" in {p.doc_no for p in passages}:
            circ = next(p for p in passages if p.doc_no == "F2")
            pol = next(p for p in passages if p.doc_no == "02")
            return Answer(text=f"[CONFLICT] Two current documents disagree. {pol.label} and {circ.label} give "
                               f"different rules. [1][2]", model=self.model,
                          citations=[{"n": 1, "doc_index": passages.index(pol), "cited_text": pol.text[:80]},
                                     {"n": 2, "doc_index": passages.index(circ), "cited_text": circ.text[:80]}])
        top = passages[0]
        body = re.sub(r"\*\*|\|", " ", top.text)
        sentences = [s.strip() for s in re.split(r"(?<=[.])\s+|\n+", body) if len(s.strip()) > 25][:3]
        quote = top.text[:120]
        text = ("(Offline mode: this is the top retrieved passage, not a written answer.) "
                + " ".join(sentences) + " [1]")
        return Answer(text=text, citations=[{"n": 1, "doc_index": 0, "cited_text": quote}], model=self.model)


def get_llm(force_offline: bool = False):
    if force_offline or not config.has_claude_credentials():
        return OfflineLLM()
    return ClaudeLLM()
