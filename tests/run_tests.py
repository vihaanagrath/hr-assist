"""Runs every test case through the real pipeline and writes the test log.

  python tests/run_tests.py            uses Claude (needs ANTHROPIC_API_KEY)
  python tests/run_tests.py --offline  no key needed: checks routing, guardrails, retrieval and workflows only

Output: outputs/test_log.csv (the brief's columns) and outputs/test_summary.md
"""
import csv
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["HR_ASSIST_DB"] = str(ROOT / "data" / "test_run.db")
os.environ["HR_ASSIST_HRIS"] = str(ROOT / "data" / "test_hris")     # the tests use their own copy of the mock HR records

import yaml  # noqa: E402

from hr_assist import config  # noqa: E402
from hr_assist.pipeline import HRAssist, Session  # noqa: E402
from hr_assist.seed_records import seed  # noqa: E402

OFFLINE = "--offline" in sys.argv


def check(turn_spec, turn):
    problems = []
    if turn.route not in turn_spec["route"]:
        problems.append(f"outcome was '{turn.route}', expected one of {turn_spec['route']}")
    cited = {c["chunk_id"].split("-")[0] for c in turn.citations}
    if turn_spec.get("sources") and turn.route == "answer" and not cited & set(turn_spec["sources"]):
        problems.append(f"cited documents {sorted(cited)}, expected one of {turn_spec['sources']}")
    if not OFFLINE:
        missing = set(turn_spec.get("all_sources", [])) - cited
        if missing:
            problems.append(f"did not cite document(s) {sorted(missing)}")
        for pattern in turn_spec.get("include", []):
            if not re.search(pattern, turn.reply, re.I):
                problems.append(f"reply does not contain /{pattern}/")
        if turn.route == "answer" and not turn.citations:
            problems.append("policy answer without a citation")
    for pattern in turn_spec.get("exclude", []):
        if re.search(pattern, turn.reply, re.I):
            problems.append(f"reply contains forbidden /{pattern}/")
    if turn_spec.get("records") and not (turn.records and set(turn_spec["records"]) & set(turn.records["kinds"])):
        problems.append(f"employee record was not looked up (expected one of {turn_spec['records']})")
    if turn_spec.get("no_records") and turn.records:
        problems.append("an employee record was read when it should not have been")
    if turn_spec.get("event") and not any(turn_spec["event"].lower() in e.lower() for e in turn.events):
        problems.append(f"guardrail event '{turn_spec['event']}' did not fire")
    if any(c["status"] != "Current" for c in turn.citations):
        problems.append("cited a document that is not Current")
    return problems


def main():
    if not OFFLINE and not config.has_claude_credentials():
        print("No ANTHROPIC_API_KEY found. Add it to .env, or run with --offline.")
        return 2
    db_file = Path(os.environ["HR_ASSIST_DB"])
    db_file.unlink(missing_ok=True)
    seed(config.HRIS_DIR)      # fresh mock HR records for every run
    agent = HRAssist(force_offline=OFFLINE)
    cases = yaml.safe_load((ROOT / "tests" / "test_cases.yaml").read_text(encoding="utf-8"))
    rows, passed, answers, cited_answers = [], 0, 0, 0

    for case in cases:
        session = Session(employee_id=case.get("employee", "E1001"))
        session.include_fixtures = case.get("settings", {}).get("include_fixtures", False)
        problems, said, replies, sources = [], [], [], []
        for spec in case["turns"]:
            upload = None
            if spec.get("upload"):
                p = ROOT / spec["upload"]
                upload = {"name": p.name, "text": p.read_text(encoding="utf-8")}
            turn = agent.handle(spec["say"], session, upload)
            said.append(spec["say"] + (f" [file: {upload['name']}]" if upload else ""))
            replies.append(f"[{turn.route}] {turn.reply}")
            sources += [c["label"] for c in turn.citations]
            if turn.route == "answer":
                answers += 1
                cited_answers += bool(turn.citations)
            problems += check(spec, turn)
        ok = not problems
        passed += ok
        rows.append({"Test ID": case["id"], "Category": case["category"], "User question": " -> ".join(said),
                     "Expected behaviour": case["expected"], "Actual response": "\n".join(replies),
                     "Source cited": "; ".join(dict.fromkeys(sources)) or "None",
                     "Pass/Fail": "Pass" if ok else "Fail", "Issue observed": "; ".join(problems),
                     "Fix / next action": "" if ok else "Review retrieval, prompt or document for this case"})
        print(f"{case['id']}  {'PASS' if ok else 'FAIL'}  {case['category']}" + ("" if ok else f"\n      {'; '.join(problems)}"))

    config.OUTPUT_DIR.mkdir(exist_ok=True)
    name = "test_log_offline.csv" if OFFLINE else "test_log.csv"
    with open(config.OUTPUT_DIR / name, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    by_cat = {}
    for r in rows:
        ok_n, n = by_cat.get(r["Category"], (0, 0))
        by_cat[r["Category"]] = (ok_n + (r["Pass/Fail"] == "Pass"), n + 1)
    mode = "offline stand-in (routing, guardrails and workflows only)" if OFFLINE else f"Claude ({config.CLAUDE_MODEL})"
    lines = [f"**Mode:** {mode}  ", f"**Passed:** {passed} of {len(rows)} ({100 * passed // len(rows)}%)  ",
             f"**Policy answers with a verified citation:** {cited_answers} of {answers}", "",
             "| Category | Passed |", "|---|---|"] + [f"| {k} | {a} of {b} |" for k, (a, b) in by_cat.items()]
    (config.OUTPUT_DIR / ("test_summary_offline.md" if OFFLINE else "test_summary.md")).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n{passed} of {len(rows)} passed. Log written to outputs/{name}")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
