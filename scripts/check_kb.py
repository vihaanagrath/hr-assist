#!/usr/bin/env python3
"""Validate the HR Assist knowledge base and regenerate the inventory.

Checks: front-matter completeness, dates, cross-references between documents,
agreement with the canonical figures, and weekdays in the holiday calendar.
Run from the project root:  python3 scripts/check_kb.py
Standard library only.
"""
import csv
import datetime as dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KB = ROOT / "knowledge_base"
DOCS = ROOT / "docs"
TODAY = dt.date.today()

REQUIRED = ["doc_id", "title", "version", "status", "owner", "approved_by",
            "effective_date", "next_review_date", "applies_to", "supersedes", "topics", "synthetic"]

TITLES = {
    "Employee Handbook": "01", "Leave and Holiday Policy": "02",
    "Attendance and Working Hours Policy": "03", "Work-from-Home and Hybrid Policy": "04",
    "Reimbursement Policy": "05", "Health Insurance and Benefits Policy": "06",
    "Payroll and Compensation FAQ": "07", "Code of Conduct": "08",
    "Grievance Redressal Policy": "09", "POSH Policy": "10",
    "Recruitment and Onboarding Policy": "11", "Resignation and Exit Policy": "12",
    "New Joiner Onboarding Guide": "13", "Exit Process Guide": "14",
}

# (description, regex, file prefixes that must contain it)
MUST = [
    ("Casual Leave 8 days", r"8 days of Casual Leave|Casual Leave \(CL\) \| 8 days", ["01", "02"]),
    ("Sick Leave 10 days", r"10 days of Sick Leave|Sick Leave \(SL\) \| 10 days", ["01", "02"]),
    ("Earned Leave 18 days", r"18 days of Earned Leave|Earned Leave \(EL\) \| 18 days", ["01", "02"]),
    ("EL cap 45 days", r"45 days", ["02", "12"]),
    ("EL encashment Basic / 30", r"Basic salary ÷ 30", ["02", "12"]),
    ("SL certificate > 2 days", r"more than 2 consecutive working days", ["02"]),
    ("10 fixed holidays", r"10 fixed Company holidays", ["01", "02"]),
    ("Internet Rs 1,000", r"₹1,000 a month", ["04", "05"]),
    ("Home-office Rs 10,000", r"₹10,000", ["04", "05"]),
    ("First 90 days in office", r"first 90 days", ["01", "04", "05", "11"]),
    ("Claim within 30 days", r"within 30 calendar days", ["04", "05"]),
    ("Parents premium Rs 1,200", r"₹1,200 a month", ["06", "07"]),
    ("Joining bonus 12 months", r"within 12 months of joining", ["07", "12"]),
    ("Abandonment 8 days", r"8 consecutive working days", ["03", "12"]),
    ("Probation 6 months", r"6 months", ["01", "11"]),
    ("Probation notice 30 days", r"30 days", ["11", "12"]),
    ("Band A notice 60 days", r"60 days", ["12"]),
    ("Salary on last working day", r"last working day of each month", ["01", "07"]),
    ("Comp-off 60 days", r"60 calendar days", ["03"]),
    ("Show-cause 5 working days", r"5 working days to reply", ["08"]),
    ("Increment 1 July", r"1 July", ["01", "07"]),
    ("Synthetic banner", r"SYNTHETIC DOCUMENT", list(TITLES.values())),
]

# Figures from the superseded policy or other wrong values that must never appear in current documents.
FORBIDDEN = [
    ("old Casual Leave figure", r"12 days of Casual Leave|Casual Leave[^|\n]{0,20}\| 12 days"),
    ("old EL accrual", r"1\.25 days"),
    ("old EL cap", r"balance of 30 days"),
    ("3 optional holidays", r"3 optional holidays"),
    ("real HR product name", r"ZenHR"),
]

errors, warnings = [], []


def front_matter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"')
    return meta


def has_section(text, sec):
    if "." in sec:
        return re.search(rf"^(\*\*)?{re.escape(sec)}\s", text, re.M) is not None
    return re.search(rf"^## {re.escape(sec)}\. ", text, re.M) is not None


files = sorted(KB.glob("*.md"))
texts = {f.name[:2]: f.read_text(encoding="utf-8") for f in files}
rows = []

if len(files) != len(TITLES):
    errors.append(f"Expected {len(TITLES)} knowledge-base documents, found {len(files)}")

for f in files:
    key, text = f.name[:2], texts[f.name[:2]]
    meta = front_matter(text)
    for field in REQUIRED:
        if not meta.get(field):
            errors.append(f"{f.name}: missing front-matter field '{field}'")
    if meta.get("status") != "Current":
        errors.append(f"{f.name}: status is '{meta.get('status')}', expected Current")
    try:
        eff = dt.date.fromisoformat(meta.get("effective_date", ""))
        rev = dt.date.fromisoformat(meta.get("next_review_date", ""))
        if eff > TODAY:
            errors.append(f"{f.name}: effective date {eff} is in the future")
        if rev < TODAY:
            errors.append(f"{f.name}: review date {rev} has passed (document is stale)")
        elif (rev - TODAY).days < 60:
            warnings.append(f"{f.name}: review due within 60 days ({rev})")
    except ValueError:
        errors.append(f"{f.name}: effective_date or next_review_date is not an ISO date")
    sections = len(re.findall(r"^## \d+\. ", text, re.M))
    body_words = len(re.sub(r"---\n.*?\n---\n", "", text, count=1, flags=re.S).split())
    rows.append({
        "no": key, "doc_id": meta.get("doc_id", ""), "title": meta.get("title", ""),
        "version": meta.get("version", ""), "status": meta.get("status", ""),
        "owner": meta.get("owner", ""), "effective_date": meta.get("effective_date", ""),
        "next_review_date": meta.get("next_review_date", ""), "file_name": f.name,
        "topics": meta.get("topics", "").strip("[]"), "sections": sections, "words": body_words,
    })

# Cross-references
names = "|".join(re.escape(t) for t in sorted(TITLES, key=len, reverse=True))
ref_a = re.compile(rf"({names})(?: v[\d.]+)?,\s+sections?\s+(\d+(?:\.\d+)?)")
ref_b = re.compile(rf"section\s+(\d+(?:\.\d+)?)\s+of the\s+({names})")
ref_count = 0
for key, text in texts.items():
    found = [(m.group(1), m.group(2)) for m in ref_a.finditer(text)]
    found += [(m.group(2), m.group(1)) for m in ref_b.finditer(text)]
    for title, sec in found:
        ref_count += 1
        target = TITLES[title]
        if target not in texts or not has_section(texts[target], sec):
            errors.append(f"{key}: reference to '{title}, section {sec}' does not resolve")

# Canonical figures
for desc, pattern, where in MUST:
    for key in where:
        if key in texts and not re.search(pattern, texts[key]):
            errors.append(f"{key}: expected to state '{desc}' (pattern: {pattern})")
for desc, pattern in FORBIDDEN:
    for key, text in texts.items():
        if re.search(pattern, text):
            errors.append(f"{key}: contains forbidden value: {desc}")

# Holiday weekdays in the leave policy
months = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August",
     "September", "October", "November", "December"], 1)}
days_checked = 0
for m in re.finditer(r"(\d{1,2}) (January|February|March|April|May|June|July|August|September|October|"
                     r"November|December) (20\d\d) \| (Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)",
                     texts.get("02", "")):
    d = dt.date(int(m.group(3)), months[m.group(2)], int(m.group(1)))
    days_checked += 1
    if d.strftime("%A") != m.group(4):
        errors.append(f"02: {d} is a {d.strftime('%A')}, document says {m.group(4)}")

# Inventory
DOCS.mkdir(exist_ok=True)
cols = ["no", "doc_id", "title", "version", "status", "owner", "effective_date",
        "next_review_date", "file_name", "topics", "sections", "words"]
with open(DOCS / "kb_inventory.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=cols)
    w.writeheader()
    w.writerows(rows)

md = ["# Knowledge-Base Inventory — HR Assist", "",
      "> **Synthetic.** All documents belong to the fictional company Zenvora Technologies. "
      "This file is generated by `scripts/check_kb.py`; do not edit it by hand.", "",
      f"Generated on {TODAY.isoformat()}. Documents: {len(rows)}. "
      f"Total words: {sum(r['words'] for r in rows):,}.", "",
      "| # | Document | Doc ID | Version | Owner | Effective | Next review | File | Topics |",
      "|---|---|---|---|---|---|---|---|---|"]
for r in rows:
    md.append(f"| {int(r['no'])} | {r['title']} | {r['doc_id']} | {r['version']} | {r['owner']} | "
              f"{r['effective_date']} | {r['next_review_date']} | `{r['file_name']}` | {r['topics']} |")
md += ["", f"All {len(rows)} documents have status **Current**. Superseded and conflicting documents used for "
       "testing are kept separately in `test_fixtures/` and are not part of this inventory."]
(DOCS / "kb_inventory.md").write_text("\n".join(md) + "\n", encoding="utf-8")

print(f"Documents: {len(rows)} | words: {sum(r['words'] for r in rows):,} | "
      f"cross-references checked: {ref_count} | holiday dates checked: {days_checked} | "
      f"figure checks: {sum(len(w) for _, _, w in MUST)}")
for w in warnings:
    print("WARNING:", w)
for e in errors:
    print("ERROR:", e)
print("RESULT:", "PASS" if not errors else f"FAIL ({len(errors)} errors)")
sys.exit(1 if errors else 0)
