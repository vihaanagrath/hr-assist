"""Creates the mock HR system: a handful of CSV files with each demo employee's records.

    python -m hr_assist.seed_records        (re)creates the files in  hris_data/

These files play the part of MyZenvora (the HR system of record). They are NOT part of the
knowledge base: they are never chunked, embedded or put in the vector store. The agent reads
them live, for the signed-in employee only, each time a question needs them.
The data is fictional and is generated relative to today's date so the demo always looks current.
"""
import csv
import random
import sys
from datetime import date, timedelta
from pathlib import Path

from . import config

HOLIDAYS = [  # date, name, office ("All", "Bengaluru", "Pune")
    ("2026-10-02", "Gandhi Jayanti", "All"), ("2026-10-20", "Dussehra", "All"),
    ("2026-11-09", "Diwali", "All"), ("2026-12-25", "Christmas", "All"),
    ("2027-01-01", "New Year's Day", "All"), ("2027-01-15", "Makar Sankranti", "All"),
    ("2027-01-26", "Republic Day", "All"), ("2027-02-19", "Chhatrapati Shivaji Maharaj Jayanti", "Pune"),
    ("2027-03-10", "Eid al-Fitr", "All"), ("2027-03-22", "Holi", "All"), ("2027-03-26", "Good Friday", "All"),
    ("2027-04-07", "Ugadi / Gudi Padwa", "All"), ("2027-05-17", "Eid al-Adha (Bakrid)", "All"),
    ("2027-10-29", "Diwali", "All"), ("2027-11-01", "Kannada Rajyotsava", "Bengaluru"),
]

EMPLOYEES = [  # id, name, joined, confirmed, manager
    ("E1001", "2024-03-11", "2024-09-11", "Rohan Iyer"),
    ("E1002", None, "", "Rohan Iyer"),                      # joined 40 days ago, on probation
    ("E1003", "2019-07-01", "2020-01-01", "Kavita Rao"),
    ("E1004", "2022-08-16", "2023-02-16", "Deepak Joshi"),
    ("H9001", "2021-01-04", "2021-07-04", "Anita Desai"),
]

# leave already recorded this year: (employee, type, start, end, days, status, reason)
LEAVE = [
    ("E1001", "Casual Leave", "2026-03-12", "2026-03-13", 2, "Approved", "Family function"),
    ("E1001", "Earned Leave", "2026-05-18", "2026-05-22", 5, "Approved", "Vacation"),
    ("E1001", "Casual Leave", "2026-06-19", "2026-06-19", 1, "Approved", "Personal work"),
    ("E1001", "Sick Leave", "2026-07-14", "2026-07-15", 2, "Approved", "Viral fever"),
    ("E1001", "Optional Holiday", "2026-08-28", "2026-08-28", 1, "Approved", "Onam"),
    ("E1001", "Casual Leave", "2026-09-03", "2026-09-04", 2, "Approved", "House shifting"),
    ("E1001", "Earned Leave", "2026-10-19", "2026-10-19", 1, "Approved", "Travel"),
    ("E1001", "Earned Leave", "2026-12-28", "2026-12-29", 2, "Pending", "Year-end break"),
    ("E1002", "Casual Leave", "2026-11-20", "2026-11-20", 1, "Approved", "Personal work"),
    ("E1003", "Earned Leave", "2026-04-13", "2026-04-24", 9, "Approved", "Vacation"),
    ("E1003", "Sick Leave", "2026-08-10", "2026-08-12", 3, "Approved", "Medical procedure"),
    ("E1003", "Casual Leave", "2026-02-06", "2026-02-06", 1, "Approved", "Personal work"),
    ("E1003", "Casual Leave", "2026-11-13", "2026-11-13", 1, "Approved", "School event"),
    ("E1004", "Sick Leave", "2026-06-02", "2026-06-05", 4, "Approved", "Dengue"),
    ("E1004", "Casual Leave", "2026-01-23", "2026-01-23", 1, "Approved", "Personal work"),
    ("E1004", "Casual Leave", "2026-10-08", "2026-10-09", 2, "Approved", "Family function"),
    ("E1004", "Earned Leave", "2026-11-23", "2026-11-27", 5, "Approved", "Home town visit"),
    ("H9001", "Earned Leave", "2026-05-04", "2026-05-08", 5, "Approved", "Vacation"),
    ("H9001", "Casual Leave", "2026-09-18", "2026-09-18", 1, "Approved", "Personal work"),
]

# opening balance carried into the year: (SL carried forward, EL carried forward)
OPENING = {"E1001": (4, 9), "E1002": (0, 0), "E1003": (10, 31.5), "E1004": (6, 12), "H9001": (8, 14)}

CLAIMS = [  # employee, type, amount, expense date, submitted, status, note
    ("E1001", "Internet", 1000, "2026-10-31", "2026-11-04", "Paid", "Paid with October salary"),
    ("E1001", "Internet", 1000, "2026-11-30", "2026-12-02", "Approved", "Will be paid with December salary"),
    ("E1001", "Local taxi", 1840, "2026-11-26", "2026-12-01", "Submitted", "Waiting for Reporting Manager approval"),
    ("E1003", "Travel - hotel", 13500, "2026-11-12", "2026-11-18", "Paid", "Paid on 28 November 2026"),
    ("E1004", "Internet", 1000, "2026-11-30", "2026-12-03", "Submitted", "Waiting for Reporting Manager approval"),
]


def _write(path: Path, header: list, rows: list):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)


def _half(x: float) -> float:
    return round(x * 2) / 2


def seed(target: Path | None = None, today: date | None = None) -> Path:
    target = Path(target or config.HRIS_DIR)
    target.mkdir(parents=True, exist_ok=True)
    today = today or date.today()
    year = today.year
    rng = random.Random(7)

    # ---- employees.csv
    emp_rows, joined = [], {}
    for emp_id, doj, confirmed, manager in EMPLOYEES:
        p = config.EMPLOYEES[emp_id]
        doj = doj or (today - timedelta(days=40)).isoformat()
        joined[emp_id] = date.fromisoformat(doj)
        emp_rows.append([emp_id, p["name"], p["band"], p["grade"], p["department"], p["office"], doj,
                         "Confirmed" if confirmed else "On probation", confirmed, manager])
    _write(target / "employees.csv", ["employee_id", "name", "band", "grade", "department", "office",
                                      "date_of_joining", "employment_status", "confirmation_date",
                                      "reporting_manager"], emp_rows)

    # ---- leave_credits.csv : what has been credited to each employee this leave year
    credit_rows = []
    for emp_id, _, _, _ in EMPLOYEES:
        doj = joined[emp_id]
        sl_open, el_open = OPENING[emp_id]
        if doj.year == year:   # joined this year: pro-rated as the Leave policy says
            months = 12 - doj.month + (1 if doj.day <= 15 else 0)
            cl, sl = _half(8 / 12 * months), _half(10 / 12 * months)
            el = 1.5 * max(0, (today.year - doj.year) * 12 + today.month - doj.month - (0 if today.day >= doj.day else 1))
            note = f"Pro-rated for joining on {doj.isoformat()}"
        else:
            cl, sl, el, note = 8, 10, 1.5 * (today.month - 1), "Full-year credit"
        credit_rows += [
            [emp_id, year, "Casual Leave", 0, cl, note],
            [emp_id, year, "Sick Leave", sl_open, sl, note],
            [emp_id, year, "Earned Leave", el_open, el, "Accrues 1.5 days for each completed month"],
            [emp_id, year, "Optional Holiday", 0, 2, "From the published optional holiday list"],
        ]
    _write(target / "leave_credits.csv", ["employee_id", "leave_year", "leave_type", "opening_balance",
                                          "credited_this_year", "note"], credit_rows)

    # ---- leave_requests.csv : every leave taken or applied for
    leave_rows = [[f"LV-{i:04d}", e, t, s, en, d, st, r, (date.fromisoformat(s) - timedelta(days=9)).isoformat()]
                  for i, (e, t, s, en, d, st, r) in enumerate(LEAVE, 1)
                  if date.fromisoformat(s) >= joined[e]]
    _write(target / "leave_requests.csv", ["request_id", "employee_id", "leave_type", "start_date", "end_date",
                                           "days", "status", "reason", "applied_on"], leave_rows)

    # ---- holiday_calendar.csv
    _write(target / "holiday_calendar.csv", ["date", "holiday", "office"], HOLIDAYS)

    # ---- attendance.csv : one row per working day for roughly the last three months
    on_leave = {}
    for e, t, s, en, d, st, r in LEAVE:
        if st == "Approved":
            day = date.fromisoformat(s)
            while day <= date.fromisoformat(en):
                on_leave[(e, day)] = t
                day += timedelta(days=1)
    holidays = {date.fromisoformat(d): (n, o) for d, n, o in HOLIDAYS}
    att_rows, start = [], today - timedelta(days=95)
    for emp_id, _, _, _ in EMPLOYEES:
        office = config.EMPLOYEES[emp_id]["office"]
        probation = emp_id == "E1002"
        shift = emp_id == "E1004"
        day = max(start, joined[emp_id])
        working_days = []
        while day < today:
            if day.weekday() < 5:
                working_days.append(day)
            day += timedelta(days=1)
        recent = working_days[-12:]
        for day in working_days:
            base = [emp_id, day.isoformat(), day.strftime("%A")]
            if day in holidays and holidays[day][1] in ("All", office):
                att_rows.append(base + ["Holiday", "", "", "", "", "No", holidays[day][0]])
                continue
            if (emp_id, day) in on_leave:
                att_rows.append(base + ["On leave", "", "", "", "", "No", on_leave[(emp_id, day)]])
                continue
            mode = "Office" if probation or shift or day.weekday() in (1, 2, 3) else "Work from home"
            start_min = (6 * 60 if shift else 9 * 60 + 10) + rng.randint(-25, 50)
            late = False
            # a few fixed events so the demo has something to talk about
            if emp_id == "E1001" and day in (recent[2], recent[7]):
                start_min, late = 10 * 60 + 47 + rng.randint(0, 12), True
            if emp_id == "E1003" and day in (recent[1], recent[4], recent[6], recent[9]):
                start_min, late = 10 * 60 + 40 + rng.randint(0, 15), True
            worked = 9 * 60 + rng.randint(-20, 45)
            cin = f"{start_min // 60:02d}:{start_min % 60:02d}"
            if emp_id == "E1001" and day == recent[-2]:      # forgot to check out
                att_rows.append(base + ["Check-out missing", mode, cin, "", "", "No",
                                        "No check-out recorded; needs regularisation"])
                continue
            if emp_id == "E1004" and day == recent[5]:       # short day
                worked = 5 * 60 + 20
            end_min = start_min + worked
            cout = f"{end_min // 60:02d}:{end_min % 60:02d}"
            status = "Present" if worked >= 480 else "Half day" if worked >= 240 else "Absent"
            att_rows.append(base + [status, mode, cin, cout, f"{worked / 60:.1f}", "Yes" if late else "No",
                                    "Checked in after 10:30" if late else ""])
    _write(target / "attendance.csv", ["employee_id", "date", "day", "status", "work_mode", "check_in",
                                       "check_out", "hours_worked", "late_mark", "remarks"], att_rows)

    # ---- claims.csv
    _write(target / "claims.csv", ["claim_id", "employee_id", "expense_type", "amount_inr", "expense_date",
                                   "submitted_on", "status", "note"],
           [[f"CLM-{i:04d}", *row] for i, row in enumerate(CLAIMS, 1)])
    return target


if __name__ == "__main__":
    out = seed(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    print(f"Mock HR records written to {out}")
    for f in sorted(out.glob("*.csv")):
        print(f"  {f.name}: {sum(1 for _ in open(f)) - 1} rows")
