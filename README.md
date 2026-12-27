# LabOps Control

**An independent AI-first operations control-room prototype** for a growing, research-led technology company.

This project demonstrates practical operating workflows across finance, suppliers, SaaS, onboarding, automation and AI-assisted reporting. It is inspired by publicly described operating needs in AI and biotech companies. It is **not affiliated with, endorsed by, or connected to Helical** and does not represent any company's internal systems. All sample records are fictional.

## What you can actually do

### Finance operations
- Review invoice register, import invoice CSVs and edit invoice statuses.
- Flag duplicate invoice IDs, overdue invoices, budget variances and data-quality problems.
- Review exceptions in a persistent action queue.
- Optionally extract invoice fields from supported supplier PDF templates; a person must verify every field.

### SaaS and vendor operations
- Maintain vendor owners, budgets, contract status and renewal dates.
- Register SaaS tools with category, owner, business purpose, seats, cost, renewal date and cancellation notice.
- Review active monthly and annualised commitments without incorrectly combining currencies.
- Identify renewals approaching within 60 days.

### People operations
- Create a six-step onboarding checklist for a new joiner.
- Assign owners, update task status and capture handover/completion notes.
- Track onboarding progress. This prototype does not provision accounts or grant access.

### Automation
- Keep a local operational event log.
- Optionally send `saas.created` and `onboarding.created` events to a Make.com custom webhook.
- See whether the webhook accepted an event. HTTP acceptance does not prove that downstream Make modules completed.

### AI operations assistant
- Optionally send a limited operational snapshot and your question to the Anthropic Claude Messages API.
- Generate evidence-based weekly reviews, risks and suggested next actions.
- The API key is read from the machine's environment; it is not stored in the repository or database.
- Without an API key, the app clearly reports that live AI is not configured. It does not fake an AI response.

### Reusable AI Skills
- `skills/operations-brief/SKILL.md`
- `skills/vendor-renewal-review/SKILL.md`
- `skills/new-joiner-onboarding/SKILL.md`

These are reusable instruction files, not agents connected to company data. See `docs/OPERATING_MODEL.md` for the operating cadence and metrics.

## Run locally (Windows PowerShell)

Python 3.10+:

```powershell
git clone https://github.com/xorn999/labops-control.git
cd labops-control
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Open `http://localhost:8501`.

After the first clone, update the local copy with:

```powershell
git pull origin main
```

Optional PDF parsing:

```powershell
python -m pip install -r requirements-invoice-parsing.txt
```

## Enable optional integrations

### Claude
Create an Anthropic API key in your own Anthropic account, then set it in the same PowerShell session before starting Streamlit:

```powershell
$env:ANTHROPIC_API_KEY = "YOUR_API_KEY"
$env:ANTHROPIC_MODEL = "claude-sonnet-4-5-20250929"
python -m streamlit run app.py
```

You are responsible for API access, model availability and usage charges. Never commit keys to GitHub.

### Make.com
Follow [workflows/make-webhook-setup.md](workflows/make-webhook-setup.md) to create and activate a custom webhook scenario. Then:

```powershell
$env:MAKE_WEBHOOK_URL = "YOUR_PRIVATE_MAKE_WEBHOOK_URL"
python -m streamlit run app.py
```

The app sends events when a SaaS tool or onboarding plan is created. The scenario itself must be configured and activated in your Make.com account. No live Make.com scenario is bundled or claimed as already deployed.

## Tests

```powershell
python -m pip install -r requirements.txt
python -m pytest -q
```

GitHub Actions compiles the Python files and runs unit tests on pushes and pull requests.

## Data storage and limitations

- The app stores data in `data/labops_control.sqlite3` on the machine running Streamlit.
- Local SQLite is suitable for a single-user demonstration, not concurrent company-wide use.
- No login, role-based permissions, managed backups, production audit controls or multi-user concurrency are implemented.
- No accounting, banking, Google Drive, Notion, Slack, HRIS or vendor-account integration is active by default.
- Make.com and Claude integrations require credentials supplied by the operator at runtime.
- The PDF parser relies on supplier-specific templates.
- The app does not approve/pay invoices, sign or cancel contracts, provision employee accounts, send supplier communications or make scientific/clinical recommendations.
- Do not upload confidential, personal, patient or proprietary research data. Use fictional demonstration records.

For a real deployment, add SSO, role-based access, managed database and backups, audit logging, secrets management, approved data retention, integration monitoring and documented human approval gates.

## Project structure

```text
app.py
src/ops_checks.py
src/ops_hub.py
data/                         Fictional CSV seed data and local SQLite DB
tests/                        Unit tests
skills/                       Reusable AI instruction files
workflows/                    Make.com setup and automation documentation
docs/OPERATING_MODEL.md       Operating cadence and metric definitions
.github/workflows/tests.yml   CI checks
```
