# LabOps Control

A small finance and vendor-operations control prototype for a growing AI or research team.

This is an independent portfolio project inspired by publicly described operations responsibilities in the biotech and AI sector. It is not affiliated with, endorsed by, or connected to any specific company. All starter vendor names, invoices, dates, usage figures and amounts are fictional demonstration records.

## What works in the app

Run the Streamlit app to use the following workflows:

- **Overview:** latest usage by vendor, pending and overdue invoice counts, budget utilisation, exception counts and a finance review note.
- **Invoice register:** import invoice CSV files, skip invoice IDs already in the register, review/edit invoice fields and statuses, and export the register.
- **PDF invoice extraction:** optional supplier-template extraction through `invoice2data`. Extracted fields are shown for human review and can be added as a pending invoice; parsing is not guaranteed for unfamiliar layouts.
- **Vendor register:** add and edit vendor records, owners, categories, monthly budgets, renewal dates and contract status.
- **Budgets and renewals:** review usage against monthly budgets, upcoming renewals and data-quality exceptions.
- **Action centre:** keep a local action queue and mark exceptions Open, In progress or Resolved.

The app uses a local SQLite database at `data/labops_control.sqlite3`. On first run it seeds the database from the fictional CSV examples. Subsequent edits and imports are stored in that database rather than being lost on Streamlit reruns.

## Run locally (Windows)

Python 3.10 or later is recommended.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
streamlit run app.py
```

If PowerShell does not allow environment activation, run the virtual environment's Python directly:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Then open the local address printed in the terminal (usually `http://localhost:8501`).

## Run the tests

```powershell
python -m pip install -r requirements.txt
pytest -q
```

The unit tests cover duplicate detection, overdue logic, renewal windows, budget variance thresholds, zero-budget handling, data-quality checks and action-queue integration. GitHub Actions runs tests and checks Python syntax on pushes and pull requests.

## Optional PDF invoice extraction

Install the optional parser dependencies to enable the PDF extraction panel:

```powershell
python -m pip install -r requirements-invoice-parsing.txt
```

The parser uses supplier-specific templates. If a PDF layout is not recognised, the app reports that no template matched. Always compare extracted fields with the original PDF before saving an invoice. The parser does not approve or post invoices.

## Project structure

```text
app.py                              Streamlit application
src/ops_checks.py                   Reusable checks and action-list logic
data/                               Fictional sample CSV data and local SQLite database
tests/test_ops_checks.py            Automated tests
scripts/extract_invoice.py          Optional command-line PDF extraction helper
templates/README.md                 Invoice-template guidance
skills/finance-ops-review.md        Reusable review instructions
workflows/automation-design.md      Proposed Make.com workflow
.github/workflows/tests.yml         GitHub Actions test workflow
```

## Automation status

`workflows/automation-design.md` describes a proposed Make.com scenario for collecting exports, running checks, creating review tasks and saving a dated report. **A live Make.com connection has not been configured or deployed.** The current app runs its checks locally.

Similarly, `skills/finance-ops-review.md` is a reusable instruction document, not a connected Claude agent.

## Important limitations

- SQLite persistence is local to the app environment. For a hosted multi-user deployment, use a persistent volume or managed database; an ephemeral hosting filesystem can lose data on restart.
- There is no login, role-based access, multi-user concurrency control or production audit trail.
- The app does not connect to accounting software, banks, cloud billing APIs, Google Drive, Slack or vendor systems.
- Invoice CSV import expects the same column names as `data/invoices.csv`.
- PDF extraction depends on matching supplier templates and requires manual verification.
- The app flags exceptions for human review. It does not approve or pay invoices, change subscriptions, or contact suppliers.

Use fictional data for demonstrations. Before using real company records, add approved data access, secure storage, access controls, backups and a human approval process.
