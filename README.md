# LabOps Control

A small finance and vendor-operations control tool for a growing AI or research team.

This is an independent portfolio project inspired by publicly described operations responsibilities in the biotech and AI sector. It is not affiliated with, endorsed by, or connected to any specific company. All vendor names, invoices, dates, usage figures and amounts in `data/` are fictional demonstration records.

## What it does

The Streamlit dashboard reads three CSV files and gives an operations reviewer a practical exception queue.

- **Accounts payable:** identifies repeated invoice IDs and overdue invoices that are not marked as paid.
- **Vendor spend:** compares monthly usage with each vendor's monthly budget. The reviewer can change the variance threshold in the sidebar.
- **Renewals:** shows contracts reaching renewal within a selected number of days.
- **Data quality:** flags unknown or missing vendor IDs, duplicate vendor IDs, missing owners, invalid amounts or dates, and inconsistent currencies.
- **Follow-up:** creates a prioritised action list that can be downloaded as a CSV.
- **Review note:** generates a short finance-operations summary.

The app is designed to support a human reviewer. It does not approve invoices, make payments, change subscriptions or contact suppliers.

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

The 14 tests cover duplicate detection, overdue logic, renewal windows, budget variance thresholds, zero-budget handling, data-quality checks and action-queue integration. GitHub Actions runs the test suite on pushes and pull requests.

## Optional PDF invoice extraction

The optional helper uses the open-source [`invoice2data`](https://github.com/invoice-x/invoice2data) package. It extracts fields from PDFs using supplier-specific templates; an unfamiliar invoice layout may not be recognised.

```powershell
python -m pip install -r requirements-invoice-parsing.txt
python scripts/extract_invoice.py path\to\invoice.pdf
```

For example, to choose a different output file:

```powershell
python scripts/extract_invoice.py path\to\invoice.pdf --output review.json
```

Always compare extracted fields with the original PDF before using them. See `templates/README.md` before adding supplier-specific templates. The helper does not approve or post invoices.

## Project structure

```text
app.py                              Streamlit dashboard
LICENSE                             MIT licence for this project
src/ops_checks.py                   Reusable checks and action-list logic
data/                               Fictional sample CSV data
tests/test_ops_checks.py            Automated tests
scripts/extract_invoice.py          Optional PDF extraction helper
templates/README.md                 Invoice-template guidance
skills/finance-ops-review.md        Reusable review instructions
workflows/automation-design.md      Proposed Make.com workflow
.github/workflows/tests.yml         GitHub Actions test workflow
```

## Automation design

`workflows/automation-design.md` describes how a scheduled Make.com scenario could collect approved CSV exports, run the checks, create a review task and save a dated report. This repository does **not** contain a live Make.com connection or claim that this workflow has been deployed.

Similarly, `skills/finance-ops-review.md` is a reusable instruction document, not a connected Claude agent.

## Current limitations and sensible next steps

- The app currently reads local CSV files; it is not connected to accounting software, bank accounts, Google Drive, Notion, Slack or cloud billing APIs.
- The sample data is intentionally small and fictional.
- The invoice parser needs matching supplier templates and manual verification.
- There is no user login, role-based access, hosted database or production audit trail.

A sensible next iteration would add CSV upload with schema validation, a dated run log, and a Make.com demo using non-sensitive sample data. Before using real company records, add approved data access, secure storage, access controls and a human approval process.
