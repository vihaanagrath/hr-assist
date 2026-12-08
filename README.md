# HR Assist — RAG-based HR Helpdesk Prototype

> **Synthetic.** Zenvora Technologies Private Limited is a fictional company. Every policy, figure and contact in this folder was written for the HR Assist end-term project prototype. Nothing here is a real policy or legal advice.

## Run the agent

```bash
./run.sh
```

Then open http://localhost:8501. The first run sets up the Python environment and builds the policy index.

**Claude key.** Without a key the app runs in offline mode: search, guardrails and workflows work, but replies show the top retrieved passage instead of a written answer. To use Claude, copy `.env.example` to `.env`, paste your Anthropic API key after `ANTHROPIC_API_KEY=`, and restart. Keep `.env` private.

## Run the tests

```bash
.venv/bin/python tests/test_retrieval.py
```

```bash
.venv/bin/python tests/run_tests.py
```

The first checks the search alone (no key needed). The second runs all 42 test cases through Claude and writes `outputs/test_log.csv` in the brief's format; add `--offline` to run it without a key.

## How it works

Read `docs/HOW_IT_WORKS.md`: the file map, the RAG flow step by step, every guardrail and where it lives, a demo script and likely Q&A. The same guide is inside the app under "How it works".

## What is here

| Path | What it is |
|---|---|
| `app.py`, `ui/` | The two pages: the employee chat (`ui/employee.py`) and the Backend workflow page (`ui/backend.py`) |
| `hris_data/`, `hr_assist/records.py` | The mock HR system (CSV) and the live lookup of the signed-in employee's records |
| `hr_assist/` | The agent: ingestion, index, retrieval, Claude calls, guardrails, pipeline, simulated records |
| `tests/` | 42 test cases, the test runner and the retrieval check |
| `docs/HOW_IT_WORKS.md` | The explain-the-build guide |
| `docs/company_profile.md` | The locked company rules: categories, bands, offices and every key figure. The source of truth for all documents |
| `knowledge_base/` | The 14 policy and guide documents the agent will answer from (about 21,600 words, 166 numbered sections) |
| `docs/kb_inventory.md`, `docs/kb_inventory.csv` | Knowledge-base inventory: title, document ID, version, owner, dates, file name, topics |
| `test_fixtures/` | Three deliberately imperfect documents for testing: a superseded policy, a conflicting circular and an upload containing a prompt injection |
| `docs/architecture_recommendation.md` | The proposed architecture, the model decision, guardrails, test plan and build order |
| `scripts/check_kb.py` | Checks the knowledge base and regenerates the inventory |

## Knowledge base

| # | Document | Version | Effective |
|---|---|---|---|
| 1 | Employee Handbook | 4.0 | 1 April 2026 |
| 2 | Leave and Holiday Policy | 3.1 | 1 January 2026 |
| 3 | Attendance and Working Hours Policy | 2.2 | 1 April 2026 |
| 4 | Work-from-Home and Hybrid Policy | 2.0 | 1 July 2026 |
| 5 | Reimbursement Policy | 3.0 | 1 April 2026 |
| 6 | Health Insurance and Benefits Policy | 2.1 | 1 April 2026 |
| 7 | Payroll and Compensation FAQ | 1.4 | 1 April 2026 |
| 8 | Code of Conduct | 3.0 | 1 April 2025 |
| 9 | Grievance Redressal Policy | 2.0 | 1 January 2026 |
| 10 | POSH Policy | 2.1 | 1 April 2026 |
| 11 | Recruitment and Onboarding Policy | 2.0 | 1 April 2026 |
| 12 | Resignation and Exit Policy | 2.1 | 1 April 2026 |

Each document starts with a metadata block (document ID, version, status, owner, approver, effective date, review date, applicability, topics) and uses numbered sections so an answer can cite "Leave and Holiday Policy v3.1, section 3.3".

## Checking the knowledge base

```bash
python3 scripts/check_kb.py
```

The check confirms that all 14 documents have complete metadata and are current, that every cross-reference between documents points to a section that exists, that the key figures agree across documents, and that every date in the holiday calendar falls on the weekday stated. It also rewrites the inventory files.

## Things to know before relying on the documents

- **Company name.** "Zenvora" and "MyZenvora" are invented placeholders. To rename, replace those two words across the folder.
- **Legal plausibility.** The policies follow common Indian practice (for example 26 weeks of maternity leave, gratuity after 5 years, Provident Fund at 12% of Basic, a 3-month limit for POSH complaints). They have not been reviewed by a lawyer.
- **2027 festival dates.** Dates marked * in the holiday calendar depend on the lunar calendar. They were checked against public holiday listings in December 2026 and can shift by a day.
- **Deliberate gaps.** Some topics are left out on purpose so the agent can be tested on "no reliable source": see `test_fixtures/README.md`.

## Hosting it (Streamlit Community Cloud)

1. Push this folder to a GitHub repository. `.env`, `data/` and `hris_data/` are ignored on purpose: the key is never uploaded, and the index and mock records are rebuilt on first start.
2. Go to share.streamlit.io, sign in with GitHub, choose **Create app**, pick the repository, branch `main` and main file `app.py`.
3. Open **Advanced settings > Secrets** and paste the contents of `.streamlit/secrets.toml.example` with your own values:
   - `ANTHROPIC_API_KEY`: your key.
   - `APP_ACCESS_CODE`: a code of your choice. Visitors must type it before they can use the app.
   - `MAX_MESSAGES_PER_VISIT` (optional): a cap per visitor, for example `"40"`.
4. Deploy. The first start takes a few minutes while it installs the packages and builds the policy index.

The employee chat is at the app's address and the workflow page is at the same address followed by `/backend`.
Records, tickets and the audit log reset whenever the host restarts the app. Set a monthly spend limit in the Anthropic Console before sharing the link.

