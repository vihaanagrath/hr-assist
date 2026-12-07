"""Live employee records: the agent's read-only window into the mock HR system (hris_data/*.csv).

How this differs from the RAG knowledge base
  * Policies are static text      -> chunked, embedded, searched by meaning (ingest.py, index.py, retrieve.py)
  * Records are live, per-person  -> looked up by employee ID with plain code, every time, never embedded

Safety rules built into this file
  * Every function takes the signed-in employee's ID from the session. The model never supplies an ID,
    so it cannot be talked into fetching someone else's records.
  * Balances are calculated here, in code:  opening + credited - approved - pending.
    The model is given the finished numbers and is told to copy them, not to do the arithmetic.
"""
import csv
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from dateutil import parser as dateparser

from . import config
from .seed_records import seed

KINDS = ("leave_balance", "leave_history", "attendance", "claims", "requests")
LEAVE_NAMES = {"casual": "Casual Leave", "cl": "Casual Leave", "sick": "Sick Leave", "sl": "Sick Leave",
               "earned": "Earned Leave", "el": "Earned Leave", "privilege": "Earned Leave", "paid": "Earned Leave",
               "annual": "Earned Leave", "optional": "Optional Holiday"}


def _read(name: str) -> list[dict]:
    path = config.HRIS_DIR / name
    if not path.exists():           # first run: create the mock HR system
        seed(config.HRIS_DIR)
    with open(path, newline="", encoding="utf-8") as fh:   # read fresh every time: the data is live
        return list(csv.DictReader(fh))


def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def fmt(x: float) -> str:
    return f"{x:g}"


def nice(d: str) -> str:
    try:
        return date.fromisoformat(d).strftime("%-d %b %Y")
    except ValueError:
        return d


# ------------------------------------------------------------------ lookups (all scoped to one employee)
def employee(emp_id: str) -> dict:
    return next((r for r in _read("employees.csv") if r["employee_id"] == emp_id), {})


def holidays(office: str, start: date | None = None, limit: int = 6) -> list[dict]:
    start = start or date.today()
    rows = [r for r in _read("holiday_calendar.csv")
            if r["office"] in ("All", office) and date.fromisoformat(r["date"]) >= start]
    return sorted(rows, key=lambda r: r["date"])[:limit]


def leave_requests(emp_id: str) -> list[dict]:
    return sorted((r for r in _read("leave_requests.csv") if r["employee_id"] == emp_id),
                  key=lambda r: r["start_date"])


def leave_balance(emp_id: str) -> list[dict]:
    """One row per leave type. available = opening + credited - approved - pending."""
    year = str(date.today().year)
    requests = [r for r in leave_requests(emp_id) if r["start_date"].startswith(year)]
    confirmed = employee(emp_id).get("employment_status") == "Confirmed"
    out = []
    for c in _read("leave_credits.csv"):
        if c["employee_id"] != emp_id or c["leave_year"] != year:
            continue
        taken = sum(_num(r["days"]) for r in requests if r["leave_type"] == c["leave_type"] and r["status"] == "Approved")
        pending = sum(_num(r["days"]) for r in requests if r["leave_type"] == c["leave_type"] and r["status"] == "Pending")
        opening, credited = _num(c["opening_balance"]), _num(c["credited_this_year"])
        note = ""
        if c["leave_type"] == "Casual Leave":
            note = f"Unused days lapse on 31 December {year}"
        elif c["leave_type"] == "Earned Leave" and not confirmed:
            note = "Accrued but cannot be taken until confirmation"
        elif c["leave_type"] == "Earned Leave":
            note = "Accrues 1.5 days for each completed month (18 a year); unused days carry forward (cap 45)"
        elif c["leave_type"] == "Sick Leave":
            note = "Unused days carry forward (up to a 20-day balance)"
        out.append({"leave_type": c["leave_type"], "opening": opening, "credited": credited, "taken": taken,
                    "pending": pending, "available": opening + credited - taken - pending, "note": note})
    return out


def attendance(emp_id: str, days: int = 30) -> list[dict]:
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    return [r for r in _read("attendance.csv") if r["employee_id"] == emp_id and r["date"] >= cutoff]


def attendance_summary(emp_id: str) -> dict:
    today = date.today()
    rows = attendance(emp_id, 62)
    this_month = today.strftime("%Y-%m")
    last_month = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    recent = [r for r in rows if r["date"] >= (today - timedelta(days=31)).isoformat()]
    count = lambda rs, key, val: sum(1 for r in rs if r[key] == val)
    return {
        "late_this_month": [r["date"] for r in rows if r["late_mark"] == "Yes" and r["date"].startswith(this_month)],
        "late_last_month": [r["date"] for r in rows if r["late_mark"] == "Yes" and r["date"].startswith(last_month)],
        "missing": [r for r in recent if r["status"] == "Check-out missing"],
        "present": count(recent, "status", "Present"), "half_days": count(recent, "status", "Half day"),
        "leave_days": count(recent, "status", "On leave"), "holidays": count(recent, "status", "Holiday"),
        "office_days": count(recent, "work_mode", "Office"), "wfh_days": count(recent, "work_mode", "Work from home"),
        "rows": recent,
    }


def claims(emp_id: str) -> list[dict]:
    return [r for r in _read("claims.csv") if r["employee_id"] == emp_id]


# ------------------------------------------------------------------ writing back (after explicit confirmation only)
def parse_day(text: str) -> date | None:
    try:
        return dateparser.parse(text, dayfirst=True, default=datetime(date.today().year, 1, 1)).date()
    except (ValueError, OverflowError, TypeError):
        return None


def working_days(start: date, end: date, office: str) -> float:
    hol = {r["date"] for r in _read("holiday_calendar.csv") if r["office"] in ("All", office)}
    n, day = 0, start
    while day <= end:
        if day.weekday() < 5 and day.isoformat() not in hol:
            n += 1
        day += timedelta(days=1)
    return n


def leave_type_name(text: str) -> str:
    for word in re.findall(r"[a-z]+", (text or "").lower()):
        if word in LEAVE_NAMES:
            return LEAVE_NAMES[word]
    return (text or "Leave").strip().title()


def add_leave_request(emp_id: str, leave_type: str, start_text: str, end_text: str, reason: str, ticket: str) -> dict | None:
    """Appends a Pending row to leave_requests.csv, so the next balance question already reflects it."""
    start, end = parse_day(start_text), parse_day(end_text or start_text)
    if not start or not end or end < start:
        return None
    office = employee(emp_id).get("office", "")
    row = {"request_id": ticket, "employee_id": emp_id, "leave_type": leave_type_name(leave_type),
           "start_date": start.isoformat(), "end_date": end.isoformat(),
           "days": fmt(working_days(start, end, office)), "status": "Pending", "reason": reason,
           "applied_on": date.today().isoformat()}
    _read("leave_requests.csv")
    with open(config.HRIS_DIR / "leave_requests.csv", "a", newline="", encoding="utf-8") as fh:
        csv.DictWriter(fh, fieldnames=list(row)).writerow(row)
    return row


# ------------------------------------------------------------------ what the answer model is given
@dataclass
class RecordPassage:
    """Looks like a retrieved policy passage so it can be cited and quote-checked in the same way,
    but it is built from the live CSV rows, not from the vector store."""
    text: str
    label: str
    chunk_id: str = "REC-live"
    doc_no: str = "REC"
    status: str = "Current"
    effective_date: str = ""
    owner: str = "MyZenvora (simulated HR system)"
    is_record: bool = True


def build_record(emp_id: str, kinds: list[str], tickets: list[dict] | None = None) -> tuple[RecordPassage, dict]:
    """Returns the text shown to the model and the structured facts used by the output checks and the UI."""
    today = date.today()
    e = employee(emp_id)
    kinds = [k for k in kinds if k in KINDS] or ["leave_balance"]
    lines = [f"Employee {emp_id}, {e.get('name')}. Joined {nice(e.get('date_of_joining', ''))}. "
             f"Status: {e.get('employment_status')}. Reporting Manager: {e.get('reporting_manager')}. "
             f"Record read on {today.strftime('%-d %B %Y')} ({today.strftime('%A')})."]
    facts = {"kinds": kinds, "tables": {}, "available": {}, "rows_read": 0}

    if "leave_balance" in kinds:
        bal = leave_balance(emp_id)
        facts["tables"]["Leave balance"] = bal
        facts["available"] = {b["leave_type"]: b["available"] for b in bal}
        facts["rows_read"] += len(bal)
        lines.append(f"\nLEAVE BALANCE for leave year {today.year} (calculated by the HR system):")
        for b in bal:
            held = f" This already holds back {fmt(b['pending'])} day(s) for requests that are pending approval." if b['pending'] else ""
            lines.append(f"- {b['leave_type']}: {fmt(b['available'])} day(s) available now.{held} "
                         f"(Opening balance {fmt(b['opening'])}, credited so far this year {fmt(b['credited'])}, "
                         f"taken {fmt(b['taken'])}, pending approval {fmt(b['pending'])}.)" + (f" {b['note']}." if b['note'] else ""))
        upcoming = holidays(e.get("office", ""), today)
        lines.append("\nUPCOMING COMPANY HOLIDAYS for this employee's office:")
        lines += [f"- {nice(h['date'])} ({date.fromisoformat(h['date']).strftime('%A')}): {h['holiday']}" for h in upcoming]
        facts["tables"]["Upcoming holidays"] = upcoming
    if "leave_history" in kinds or "leave_balance" in kinds or "requests" in kinds:
        reqs = [r for r in leave_requests(emp_id) if r["start_date"][:4] == str(today.year) or r["status"] == "Pending"]
        facts["tables"]["Leave taken and applied"] = reqs
        facts["rows_read"] += len(reqs)
        lines.append(f"\nLEAVE TAKEN AND APPLIED in {today.year}:")
        lines += [f"- {r['request_id']}: {r['leave_type']}, {nice(r['start_date'])} to {nice(r['end_date'])}, "
                  f"{r['days']} day(s), status {r['status']}. Reason: {r['reason']}." for r in reqs] or ["- None."]
    if "attendance" in kinds:
        a = attendance_summary(emp_id)
        facts["tables"]["Attendance (last 31 days)"] = a["rows"]
        facts["rows_read"] += len(a["rows"])
        lines.append(f"\nATTENDANCE, last 31 days: present {a['present']} days, half days {a['half_days']}, "
                     f"on leave {a['leave_days']}, holidays {a['holidays']}. Worked from office {a['office_days']} days, "
                     f"from home {a['wfh_days']} days.")
        dates = lambda ds: (" (" + ", ".join(nice(d) for d in ds) + ")") if ds else ""
        lines.append(f"Late marks this calendar month ({today.strftime('%B %Y')}): {len(a['late_this_month'])}{dates(a['late_this_month'])}. "
                     f"Late marks last calendar month: {len(a['late_last_month'])}{dates(a['late_last_month'])}. "
                     f"The record is complete up to {nice(a['rows'][-1]['date']) if a['rows'] else 'n/a'}.")
        for m in a["missing"]:
            lines.append(f"Check-out missing on {nice(m['date'])} ({m['day']}): checked in at {m['check_in']}, no check-out recorded. Not yet regularised.")
        lines.append("Daily record, most recent first:")
        lines += [f"- {nice(r['date'])} {r['day'][:3]}: {r['status']}"
                  + (f", {r['work_mode']}, in {r['check_in']}, out {r['check_out'] or 'missing'}" if r['check_in'] else "")
                  + (", late mark" if r['late_mark'] == 'Yes' else "") + (f" ({r['remarks']})" if r['remarks'] and r['late_mark'] != 'Yes' else "")
                  for r in reversed(a["rows"][-15:])]
    if "claims" in kinds:
        cl = claims(emp_id)
        facts["tables"]["Reimbursement claims"] = cl
        facts["rows_read"] += len(cl)
        lines.append("\nREIMBURSEMENT CLAIMS:")
        lines += [f"- {c['claim_id']}: {c['expense_type']}, Rs {c['amount_inr']}, expense date {nice(c['expense_date'])}, "
                  f"submitted {nice(c['submitted_on'])}, status {c['status']}. {c['note']}." for c in cl] or ["- None on record."]
    if "requests" in kinds:
        lines.append("\nREQUESTS PREPARED THROUGH HR ASSIST (simulated tickets):")
        lines += [f"- REQ-{t['id']:04d}: {t['type']}, created {t['created_at'][:10]}, status {t['status']}. Not approved yet."
                  for t in (tickets or [])] or ["- None."]
        facts["tables"]["HR Assist tickets"] = tickets or []

    label = f"Your MyZenvora record (simulated), read {today.strftime('%-d %b %Y')}"
    return RecordPassage(text="\n".join(lines), label=label, effective_date=today.isoformat()), facts


# ------------------------------------------------------------------ output check
NUM = r"(\d+(?:\.\d+)?)"
CLAIM = re.compile(rf"(?i)\b{NUM}\s*(?:days?)?\s*(?:of\s+)?(casual|sick|earned|optional)\b|\b(casual|sick|earned|optional)[^.\n]{{0,40}}?\b{NUM}\s*days?\b")


def check_balance_claims(reply: str, available: dict) -> list[str]:
    """A reply must never say the employee has MORE leave available than the record shows."""
    problems = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", reply):
        if not re.search(r"(?i)\b(available|remaining|left|balance)\b", sentence):
            continue
        if re.search(r"(?i)\b(entitle|credited|opening|taken|per (leave )?year|carry|cap|maximum|up to|lapse)", sentence):
            continue
        for m in CLAIM.finditer(sentence):
            number = float(m.group(1) or m.group(4))
            name = LEAVE_NAMES[(m.group(2) or m.group(3)).lower()]
            if name in available and number > available[name] + 1e-9:
                problems.append(f"said {fmt(number)} for {name}; the record shows {fmt(available[name])}")
    return problems
