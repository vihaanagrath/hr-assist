"""Simulated HR back end: tickets, handoffs to HR and an audit log, in one SQLite file.

Nothing here is connected to a real HR system. It exists so the prototype can show
request preparation, human handoff and audit logging honestly.
"""
import json
import sqlite3
from datetime import datetime

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, employee_id TEXT, type TEXT,
    fields TEXT, policy_refs TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS handoffs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, employee_id TEXT, category TEXT,
    summary TEXT, policy_refs TEXT, urgency TEXT, next_step TEXT, status TEXT, assigned_to TEXT);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, session_id TEXT, employee_id TEXT, message TEXT,
    route TEXT, sources TEXT, guardrail_events TEXT, reply TEXT, latency_ms INTEGER, model TEXT);
CREATE TABLE IF NOT EXISTS traces (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, employee_id TEXT, message TEXT, route TEXT, trace TEXT);
"""


def connect():
    config.DATA_DIR.mkdir(exist_ok=True)
    con = sqlite3.connect(config.DB_PATH)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    _scrub_identity(con)
    return con


def _scrub_identity(con):
    """The audit log and traces are anonymous. Rows written by an older version that still carry an
    employee ID are cleaned once: the ID and name are removed from the text and the ID column is emptied."""
    from .guardrails import anonymise
    for table, fields in (("audit_log", ("message", "reply", "guardrail_events")), ("traces", ("message", "trace"))):
        old = con.execute(f"SELECT * FROM {table} WHERE employee_id IS NOT NULL").fetchall()
        for row in old:
            emp = row["employee_id"]
            name = config.EMPLOYEES.get(emp, {}).get("name", "")
            values = [anonymise(row[f], emp, name) for f in fields]
            sets = ", ".join(f"{f}=?" for f in fields)
            con.execute(f"UPDATE {table} SET {sets}, employee_id=NULL WHERE id=?", (*values, row["id"]))
        if old:
            if table == "audit_log":
                con.execute("UPDATE audit_log SET session_id=NULL")
            con.commit()


def _now():
    return datetime.now().isoformat(timespec="seconds")


def create_ticket(employee_id, req_type, fields, policy_refs) -> str:
    with connect() as con:
        cur = con.execute("INSERT INTO tickets (created_at, employee_id, type, fields, policy_refs, status) "
                          "VALUES (?,?,?,?,?,?)",
                          (_now(), employee_id, req_type, json.dumps(fields), json.dumps(policy_refs),
                           "Submitted (simulated) - awaiting approver"))
        return f"REQ-{cur.lastrowid:04d}"


def create_handoff(employee_id, category, summary, policy_refs, urgency, next_step) -> str:
    with connect() as con:
        cur = con.execute("INSERT INTO handoffs (created_at, employee_id, category, summary, policy_refs, urgency, "
                          "next_step, status, assigned_to) VALUES (?,?,?,?,?,?,?,?,?)",
                          (_now(), employee_id, category, summary, json.dumps(policy_refs), urgency, next_step,
                           "Open", ""))
        return f"HND-{cur.lastrowid:04d}"


def log_turn(message, route, sources, events, reply, latency_ms, model):
    """One row per turn, with no employee ID and no session ID: the log shows what was asked, not who asked."""
    with connect() as con:
        con.execute("INSERT INTO audit_log (ts, session_id, employee_id, message, route, sources, guardrail_events, "
                    "reply, latency_ms, model) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (_now(), None, None, message, route, json.dumps(sources), json.dumps(events),
                     reply, latency_ms, model))


def save_trace(message, route, trace: dict):
    """The full step-by-step record of one message, shown on the Backend workflow canvas. Stored without identity."""
    with connect() as con:
        con.execute("INSERT INTO traces (ts, employee_id, message, route, trace) VALUES (?,?,?,?,?)",
                    (_now(), None, message, route, json.dumps(trace, default=str)))


def rows(table, employee_id=None, limit=200):
    with connect() as con:
        if employee_id:
            cur = con.execute(f"SELECT * FROM {table} WHERE employee_id=? ORDER BY id DESC LIMIT ?", (employee_id, limit))
        else:
            cur = con.execute(f"SELECT * FROM {table} ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in cur.fetchall()]


def update(table, numeric_id, **values):
    cols = ", ".join(f"{k}=?" for k in values)
    with connect() as con:
        con.execute(f"UPDATE {table} SET {cols} WHERE id=?", (*values.values(), numeric_id))
