from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).parent
DB_PATH = ROOT / "data" / "labops_control.sqlite3"
sys.path.insert(0, str(ROOT / "src"))
from ops_checks import (  # noqa: E402
    build_action_list,
    finance_summary,
    find_budget_variances,
    find_data_quality_issues,
    find_duplicate_invoices,
    find_overdue_invoices,
    find_upcoming_renewals,
    prepare_data,
)

VENDOR_COLUMNS = ["vendor_id", "vendor_name", "category", "owner", "monthly_budget", "renewal_date", "criticality", "contract_status"]
INVOICE_COLUMNS = ["invoice_id", "vendor_id", "invoice_date", "due_date", "amount", "currency", "status", "reference"]
USAGE_COLUMNS = ["month", "vendor_id", "usage_amount", "currency", "units"]
INVOICE_STATUSES = ["Pending review", "Approved", "Rejected", "Paid", "Unpaid"]


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def initialise_database():
    with connect() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS vendors (
            vendor_id TEXT PRIMARY KEY, vendor_name TEXT NOT NULL, category TEXT,
            owner TEXT, monthly_budget REAL, renewal_date TEXT, criticality TEXT,
            contract_status TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS invoices (
            invoice_id TEXT PRIMARY KEY, vendor_id TEXT, invoice_date TEXT, due_date TEXT,
            amount REAL, currency TEXT, status TEXT, reference TEXT,
            source_filename TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT, month TEXT, vendor_id TEXT,
            usage_amount REAL, currency TEXT, units TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS actions (
            action_key TEXT PRIMARY KEY, priority TEXT, area TEXT, item TEXT,
            action TEXT, state TEXT DEFAULT 'Open', updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        if conn.execute("SELECT COUNT(*) FROM vendors").fetchone()[0] == 0:
            seed_vendors = pd.read_csv(ROOT / "data" / "vendors.csv")
            seed_vendors.to_sql("vendors", conn, if_exists="append", index=False)
        if conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0] == 0:
            seed_invoices = pd.read_csv(ROOT / "data" / "invoices.csv")
            seed_invoices = seed_invoices.drop_duplicates(subset=["invoice_id"], keep="first")
            seed_invoices["source_filename"] = "sample_data"
            seed_invoices.to_sql("invoices", conn, if_exists="append", index=False)
        if conn.execute("SELECT COUNT(*) FROM usage").fetchone()[0] == 0:
            pd.read_csv(ROOT / "data" / "usage.csv").to_sql("usage", conn, if_exists="append", index=False)


def load_data():
    with connect() as conn:
        vendors = pd.read_sql_query("SELECT * FROM vendors ORDER BY vendor_name", conn)
        invoices = pd.read_sql_query("SELECT invoice_id,vendor_id,invoice_date,due_date,amount,currency,status,reference,source_filename FROM invoices ORDER BY invoice_date DESC", conn)
        usage = pd.read_sql_query("SELECT month,vendor_id,usage_amount,currency,units FROM usage ORDER BY month DESC", conn)
    return vendors, invoices, usage


def save_edited_table(table: str, frame: pd.DataFrame, key_column: str, columns: list[str]):
    with connect() as conn:
        for _, row in frame.iterrows():
            values = {column: (None if pd.isna(row.get(column)) else row.get(column)) for column in columns}
            assignments = ", ".join(f"{column}=excluded.{column}" for column in columns if column != key_column)
            placeholders = ", ".join("?" for _ in columns)
            conn.execute(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders}) "
                f"ON CONFLICT({key_column}) DO UPDATE SET {assignments}",
                [values[column] for column in columns],
            )


def add_invoice_rows(frame: pd.DataFrame, filename: str):
    required = set(INVOICE_COLUMNS)
    missing = required - set(frame.columns)
    if missing:
        raise ValueError("Missing required columns: " + ", ".join(sorted(missing)))
    clean = frame[INVOICE_COLUMNS].copy()
    clean["invoice_id"] = clean["invoice_id"].astype(str).str.strip()
    if clean["invoice_id"].eq("").any():
        raise ValueError("Every invoice needs an invoice_id.")
    clean["amount"] = pd.to_numeric(clean["amount"], errors="coerce")
    if clean["amount"].isna().any() or clean["amount"].le(0).any():
        raise ValueError("Invoice amounts must be valid numbers greater than zero.")
    clean["status"] = clean["status"].fillna("Pending review")
    clean["currency"] = clean["currency"].fillna("EUR")
    clean["source_filename"] = filename
    with connect() as conn:
        existing = set(pd.read_sql_query("SELECT invoice_id FROM invoices", conn)["invoice_id"].astype(str))
        duplicate_ids = sorted(set(clean["invoice_id"]) & existing)
        clean = clean.drop_duplicates(subset=["invoice_id"], keep="first")
        clean = clean[~clean["invoice_id"].isin(existing)]
        if not clean.empty:
            clean.to_sql("invoices", conn, if_exists="append", index=False)
    return len(clean), duplicate_ids


def action_fingerprint(row):
    return "|".join(str(row.get(k, "")) for k in ["priority", "area", "item", "action"])


def sync_actions(actions: pd.DataFrame):
    with connect() as conn:
        for _, row in actions.iterrows():
            key = action_fingerprint(row)
            conn.execute(
                """INSERT INTO actions(action_key,priority,area,item,action,state)
                   VALUES(?,?,?,?,?,'Open') ON CONFLICT(action_key) DO NOTHING""",
                (key, row["priority"], row["area"], row["item"], row["action"]),
            )


def get_actions():
    with connect() as conn:
        return pd.read_sql_query("SELECT * FROM actions ORDER BY CASE priority WHEN 'High' THEN 0 ELSE 1 END, updated_at DESC", conn)


def update_action_states(frame: pd.DataFrame):
    with connect() as conn:
        for _, row in frame.iterrows():
            conn.execute("UPDATE actions SET state=?, updated_at=CURRENT_TIMESTAMP WHERE action_key=?",
                         (row["state"], row["action_key"]))


def render_pdf_extraction():
    st.markdown("#### PDF invoice extraction")
    st.caption("Optional parser. Results are suggestions only and must be checked against the original PDF.")
    pdf = st.file_uploader("Upload an invoice PDF", type=["pdf"], key="invoice_pdf")
    if pdf is None:
        return
    if st.button("Try extracting invoice fields", key="extract_pdf"):
        try:
            from invoice2data import extract_data
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as temp:
                temp.write(pdf.getvalue())
                temp_path = Path(temp.name)
            try:
                extracted = extract_data(str(temp_path))
            finally:
                temp_path.unlink(missing_ok=True)
            if not extracted:
                st.warning("No installed invoice template matched this PDF. You can still import a CSV invoice export.")
            else:
                st.session_state["pdf_extracted"] = extracted
                st.json(extracted)
        except ImportError:
            st.error("PDF extraction is optional. Install dependencies from requirements-invoice-parsing.txt to enable it.")
        except Exception as exc:
            st.error(f"Could not parse this PDF: {exc}")
    extracted = st.session_state.get("pdf_extracted")
    if extracted:
        st.info("Review the extracted values. They are not saved automatically.")
        candidate = {
            "invoice_id": str(extracted.get("invoice_number", extracted.get("invoice_id", ""))),
            "vendor_id": "",
            "invoice_date": str(extracted.get("date", "")),
            "due_date": str(extracted.get("due_date", "")),
            "amount": extracted.get("amount", ""),
            "currency": str(extracted.get("currency", "EUR")),
            "status": "Pending review",
            "reference": str(extracted.get("desc", extracted.get("description", "PDF import"))),
        }
        with st.form("pdf_invoice_review"):
            candidate["invoice_id"] = st.text_input("Invoice ID", candidate["invoice_id"])
            candidate["vendor_id"] = st.selectbox("Match vendor", [""] + load_data()[0]["vendor_id"].astype(str).tolist())
            candidate["invoice_date"] = st.text_input("Invoice date", candidate["invoice_date"])
            candidate["due_date"] = st.text_input("Due date", candidate["due_date"])
            candidate["amount"] = st.text_input("Amount", str(candidate["amount"]))
            candidate["currency"] = st.text_input("Currency", candidate["currency"])
            candidate["reference"] = st.text_input("Description", candidate["reference"])
            if st.form_submit_button("Add as pending invoice"):
                try:
                    candidate["amount"] = float(candidate["amount"])
                    count, duplicates = add_invoice_rows(pd.DataFrame([candidate]), pdf.name)
                    if count:
                        st.success("Invoice added as Pending review.")
                        st.session_state.pop("pdf_extracted", None)
                        st.rerun()
                    else:
                        st.warning(f"Invoice was not added. Existing invoice ID: {', '.join(duplicates)}")
                except Exception as exc:
                    st.error(str(exc))


st.set_page_config(page_title="LabOps Control", page_icon="📊", layout="wide")

# A restrained visual system: deep navy, warm neutral canvas and clear operational states.
st.markdown("""
<style>
    :root {
        --ink: #17243a;
        --muted: #68758a;
        --navy: #172b4d;
        --blue: #3867d6;
        --canvas: #f4f6fa;
        --line: #e5eaf1;
    }
    [data-testid="stAppViewContainer"] { background: var(--canvas); }
    [data-testid="stHeader"] { background: rgba(244,246,250,.88); }
    .main .block-container {
        max-width: 1480px;
        padding-top: 2rem;
        padding-bottom: 3rem;
    }
    [data-testid="stSidebar"] > div:first-child {
        background: #14233b;
        border-right: 1px solid #263957;
    }
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
    [data-testid="stSidebar"] label,
    [data-testid="stSidebar"] h1,
    [data-testid="stSidebar"] h2,
    [data-testid="stSidebar"] h3 {
        color: #e8eef8;
    }
    [data-testid="stSidebar"] [data-testid="stCaptionContainer"] {
        color: #aab8cd;
    }
    .labops-brand {
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 5px 0 22px;
        border-bottom: 1px solid rgba(255,255,255,.13);
        margin-bottom: 20px;
    }
    .labops-mark {
        display: grid;
        place-items: center;
        width: 42px;
        height: 42px;
        border-radius: 12px;
        background: #2e5fc6;
        color: white;
        font-size: 19px;
        font-weight: 800;
        letter-spacing: -1px;
    }
    .labops-brand-name { color: white; font-size: 16px; font-weight: 750; line-height: 1.2; }
    .labops-brand-sub { color: #aab8cd; font-size: 11px; margin-top: 4px; letter-spacing: .08em; text-transform: uppercase; }
    .labops-hero {
        padding: 5px 0 20px;
        margin-bottom: 8px;
    }
    .labops-eyebrow {
        color: var(--blue);
        font-size: 11px;
        font-weight: 800;
        letter-spacing: .13em;
        text-transform: uppercase;
        margin-bottom: 8px;
    }
    .labops-hero h1 {
        color: var(--ink);
        font-size: clamp(29px, 3vw, 39px);
        font-weight: 780;
        letter-spacing: -1.5px;
        line-height: 1.1;
        margin: 0 0 9px;
    }
    .labops-hero p { color: var(--muted); font-size: 14px; margin: 0; }
    [data-testid="stMetric"] {
        background: #fff;
        border: 1px solid var(--line);
        border-radius: 13px;
        padding: 17px 18px;
        box-shadow: 0 2px 8px rgba(20,35,59,.035);
    }
    [data-testid="stMetricLabel"] p {
        color: var(--muted);
        font-size: 12px;
        font-weight: 650;
    }
    [data-testid="stMetricValue"] {
        color: var(--ink);
        font-size: 27px;
        font-weight: 750;
    }
    [data-testid="stTabs"] [role="tablist"] {
        gap: 7px;
        border-bottom: 1px solid var(--line);
    }
    [data-testid="stTabs"] button[role="tab"] {
        color: #637087;
        font-size: 13px;
        font-weight: 650;
        padding: 11px 15px;
        border-radius: 9px 9px 0 0;
    }
    [data-testid="stTabs"] button[role="tab"][aria-selected="true"] {
        color: var(--blue);
        background: #eaf0ff;
    }
    h2, h3 { color: var(--ink); letter-spacing: -.35px; }
    [data-testid="stDataFrame"], [data-testid="stTable"] {
        border: 1px solid var(--line);
        border-radius: 11px;
        overflow: hidden;
        background: white;
    }
    [data-testid="stExpander"] {
        background: white;
        border: 1px solid var(--line);
        border-radius: 11px;
    }
    .stButton button, .stDownloadButton button, [data-testid="stFormSubmitButton"] button {
        border-radius: 9px;
        font-weight: 650;
        min-height: 40px;
    }
    .stButton button[kind="primary"], [data-testid="stFormSubmitButton"] button[kind="primary"] {
        background: var(--navy);
        border-color: var(--navy);
    }
    [data-testid="stAlert"] { border-radius: 10px; }
    [data-testid="stCaptionContainer"] p { color: var(--muted); }
    @media (max-width: 800px) {
        .main .block-container { padding: 1.1rem 1rem 2rem; }
        .labops-hero h1 { font-size: 29px; }
    }
</style>
<div class="labops-hero">
  <div class="labops-eyebrow">Operations workspace · Demo environment</div>
  <h1>LabOps Control</h1>
  <p>One place to review spend, suppliers, onboarding and operational follow-through.</p>
</div>
""", unsafe_allow_html=True)

initialise_database()
vendors_raw, invoices_raw, usage_raw = load_data()
vendors, invoices, usage = prepare_data(vendors_raw, invoices_raw, usage_raw)

with st.sidebar:
    st.markdown("""
    <div class="labops-brand">
      <div class="labops-mark">L</div>
      <div>
        <div class="labops-brand-name">LabOps Control</div>
        <div class="labops-brand-sub">Operations workspace</div>
      </div>
    </div>
    """, unsafe_allow_html=True)
    st.header("Review settings")
    as_of = st.date_input("Review date", value=pd.Timestamp.today().date())
    renewal_window = st.slider("Renewal window (days)", 15, 120, 60)
    variance_threshold = st.slider("Budget variance threshold (%)", 0, 50, 15, 5) / 100
    st.caption("Changes to vendors and invoices are stored in the local SQLite database.")

duplicates = find_duplicate_invoices(invoices)
overdue = find_overdue_invoices(invoices, as_of)
variances = find_budget_variances(vendors, usage, variance_threshold)
renewals = find_upcoming_renewals(vendors, as_of, renewal_window)
quality = find_data_quality_issues(vendors, invoices, usage)
calculated_actions = build_action_list(vendors, invoices, usage, as_of, renewal_window, variance_threshold)
sync_actions(calculated_actions)
all_actions = get_actions()

pending_count = int(invoices["status"].fillna("").str.lower().isin(["pending review", "unpaid", "pending"]).sum())
overdue_count = len(overdue)
budget_total = vendors["monthly_budget"].fillna(0).sum()
spend_total = usage.loc[usage["month"] == usage["month"].max(), "usage_amount"].sum() if not usage.empty else 0
budget_used = (spend_total / budget_total * 100) if budget_total > 0 else 0

m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Vendors", len(vendors))
m2.metric("Latest usage", f"€{spend_total:,.0f}")
m3.metric("Pending invoices", pending_count)
m4.metric("Overdue invoices", overdue_count)
m5.metric("Budget used", f"{budget_used:.0f}%")

overview, invoice_tab, vendor_tab, budget_tab, action_tab = st.tabs(
    ["Overview", "Invoices", "Vendors", "Budgets & renewals", "Action centre"]
)

with overview:
    st.subheader("Spend by vendor")
    latest_month = usage["month"].max() if not usage.empty else None
    latest_usage = usage[usage["month"] == latest_month] if latest_month else usage
    spend = latest_usage.groupby("vendor_id", as_index=False)["usage_amount"].sum().merge(
        vendors[["vendor_id", "vendor_name"]], on="vendor_id", how="left"
    )
    left, right = st.columns([1.2, 1])
    with left:
        if not spend.empty:
            st.bar_chart(spend.set_index("vendor_name")["usage_amount"])
        else:
            st.info("No usage records yet.")
    with right:
        st.dataframe(spend.rename(columns={"vendor_name": "Vendor", "usage_amount": "Latest usage (€)"}),
                     hide_index=True, use_container_width=True)
    st.subheader("Exceptions at a glance")
    e1, e2, e3, e4 = st.columns(4)
    e1.metric("Duplicate invoice IDs", duplicates["invoice_id"].nunique() if not duplicates.empty else 0)
    e2.metric("Budget exceptions", len(variances))
    e3.metric("Upcoming renewals", len(renewals))
    e4.metric("Data-quality issues", len(quality))
    st.subheader("Finance review note")
    st.code(finance_summary(vendors, invoices, usage, as_of), language="text")

with invoice_tab:
    st.subheader("Invoice register")
    st.caption("Upload a CSV with the same columns as the sample invoice file. New invoice IDs are added as pending review.")
    csv_file = st.file_uploader("Import invoice CSV", type=["csv"], key="invoice_csv")
    if csv_file is not None and st.button("Import CSV invoices", key="import_invoice_csv"):
        try:
            imported = pd.read_csv(csv_file)
            count, duplicate_ids = add_invoice_rows(imported, csv_file.name)
            record_event(DB_PATH, "invoice.csv_imported", "Finance", csv_file.name, f"Imported {count} new invoice(s); skipped {len(duplicate_ids)} existing IDs.")
            webhook_result = send_make_event("invoice.csv_imported", {"filename": csv_file.name, "new_invoices": count, "duplicates_skipped": len(duplicate_ids)})
            if webhook_result.get("sent"):
                record_event(DB_PATH, "make.webhook_received", "Automation", csv_file.name, "Make.com accepted invoice import event; downstream completion is not confirmed.")
            elif os.environ.get("MAKE_WEBHOOK_URL"):
                record_event(DB_PATH, "make.webhook_failed", "Automation", csv_file.name, str(webhook_result.get("reason", "Webhook failed")))
            st.success(f"Imported {count} new invoice(s).")
            if duplicate_ids:
                st.warning("Skipped existing invoice IDs: " + ", ".join(duplicate_ids))
            st.rerun()
        except Exception as exc:
            st.error(f"Import failed: {exc}")
    render_pdf_extraction()
    st.divider()
    editable_invoices = invoices_raw[INVOICE_COLUMNS].copy()
    edited_invoices = st.data_editor(
        editable_invoices, key="invoice_editor", hide_index=True, use_container_width=True,
        num_rows="dynamic",
        column_config={
            "vendor_id": st.column_config.SelectboxColumn("Vendor", options=vendors_raw["vendor_id"].astype(str).tolist()),
            "status": st.column_config.SelectboxColumn("Status", options=INVOICE_STATUSES),
            "amount": st.column_config.NumberColumn("Amount", min_value=0.01, format="%.2f"),
        },
    )
    if st.button("Save invoice changes", type="primary"):
        try:
            if edited_invoices["invoice_id"].astype(str).duplicated().any():
                raise ValueError("Invoice IDs must be unique in the register.")
            save_edited_table("invoices", edited_invoices, "invoice_id", INVOICE_COLUMNS)
            record_event(DB_PATH, "invoice.register_saved", "Finance", "Invoice register", f"Saved {len(edited_invoices)} invoice rows.")
            send_make_event("invoice.register_saved", {"invoice_rows": len(edited_invoices)})
            st.success("Invoice register saved.")
            st.rerun()
        except Exception as exc:
            st.error(str(exc))
    st.download_button("Download invoice register", invoices_raw[INVOICE_COLUMNS].to_csv(index=False).encode("utf-8"),
                       "invoice_register.csv", "text/csv")

with vendor_tab:
    st.subheader("Vendor register")
    st.caption("Edit owners, budgets, renewal dates and contract details. Changes are saved to the local database.")
    edited_vendors = st.data_editor(
        vendors_raw[VENDOR_COLUMNS], key="vendor_editor", hide_index=True, use_container_width=True,
        num_rows="dynamic",
        column_config={"monthly_budget": st.column_config.NumberColumn("Monthly budget (€)", min_value=0, format="%.2f")},
    )
    if st.button("Save vendor changes", type="primary"):
        try:
            if edited_vendors["vendor_id"].astype(str).duplicated().any():
                raise ValueError("Vendor IDs must be unique.")
            save_edited_table("vendors", edited_vendors, "vendor_id", VENDOR_COLUMNS)
            record_event(DB_PATH, "vendor.register_saved", "Vendors", "Vendor register", f"Saved {len(edited_vendors)} vendor rows.")
            send_make_event("vendor.register_saved", {"vendor_rows": len(edited_vendors)})
            st.success("Vendor register saved.")
            st.rerun()
        except Exception as exc:
            st.error(str(exc))

with budget_tab:
    st.subheader("Usage versus monthly budget")
    if variances.empty:
        st.success("No usage/budget exceptions at the selected threshold.")
    else:
        display = variances.copy()
        display["variance_pct"] = display["variance_pct"].map(lambda x: f"{x:.1%}")
        st.dataframe(display, hide_index=True, use_container_width=True)
    st.subheader("Upcoming contract renewals")
    st.dataframe(renewals, hide_index=True, use_container_width=True)
    st.subheader("Data-quality checks")
    if quality.empty:
        st.success("No data-quality issues found.")
    else:
        st.dataframe(quality, hide_index=True, use_container_width=True)

with action_tab:
    st.subheader("Operations action queue")
    st.caption("Exceptions are synchronised into a persistent local queue. Mark an item resolved or leave it open for follow-up.")
    if all_actions.empty:
        st.success("No actions generated for this review.")
    else:
        editable_actions = all_actions[["action_key", "priority", "area", "item", "action", "state"]].copy()
        changed_actions = st.data_editor(
            editable_actions, key="action_editor", hide_index=True, use_container_width=True,
            disabled=["action_key", "priority", "area", "item", "action"],
            column_config={"state": st.column_config.SelectboxColumn("State", options=["Open", "In progress", "Resolved"])},
        )
        if st.button("Save action statuses"):
            update_action_states(changed_actions)
            record_event(DB_PATH, "actions.updated", "Operations", "Action queue", f"Updated {len(changed_actions)} action statuses.")
            send_make_event("actions.updated", {"action_rows": len(changed_actions)})
            st.success("Action statuses saved.")
            st.rerun()
        st.download_button("Download action queue", all_actions.to_csv(index=False).encode("utf-8"),
                           "labops_action_queue.csv", "text/csv")

st.caption("Human review only: this prototype does not make payments, send supplier messages, or auto-approve invoices. SQLite storage is local to the app environment; hosted deployments need a persistent database volume or managed database.")


# Extended operating-system modules: subscriptions, onboarding, automation and AI.
from ops_hub import (
    initialise_hub,
    list_subscriptions,
    add_subscription,
    list_onboarding,
    create_onboarding,
    update_onboarding_task,
    list_events,
    record_event,
    send_make_event,
    ask_claude,
)

initialise_hub(DB_PATH)

st.divider()
st.header("Company operating system")
st.caption("Additional operating workflows. Integrations are activated only when you provide your own credentials in the local environment.")

saas_tab, onboarding_tab, automation_tab, copilot_tab = st.tabs(
    ["SaaS & vendors", "People & onboarding", "Automation log", "AI operations assistant"]
)

with saas_tab:
    st.subheader("SaaS portfolio")
    subscriptions = list_subscriptions(DB_PATH)
    if not subscriptions.empty:
        active = subscriptions[subscriptions["status"].str.lower().eq("active")]
        monthly_by_currency = pd.to_numeric(active["monthly_cost"], errors="coerce").fillna(0).groupby(active["currency"]).sum().to_dict()
        monthly_label = " · ".join(f"{currency} {amount:,.2f}" for currency, amount in sorted(monthly_by_currency.items())) or "—"
        annual_label = " · ".join(f"{currency} {amount * 12:,.2f}" for currency, amount in sorted(monthly_by_currency.items())) or "—"
        c1, c2, c3 = st.columns(3)
        c1.metric("Active tools", len(active))
        c2.metric("Monthly committed spend", monthly_label)
        c3.metric("Annualised run rate", annual_label)
        st.dataframe(subscriptions, hide_index=True, use_container_width=True)
        st.download_button("Export SaaS register", subscriptions.to_csv(index=False).encode("utf-8"), "saas_register.csv", "text/csv")
    else:
        st.info("No SaaS tools registered yet.")
    with st.expander("Add a SaaS tool or vendor"):
        with st.form("new_subscription"):
            s1, s2 = st.columns(2)
            tool_name = s1.text_input("Tool / supplier name")
            tool_category = s2.selectbox("Category", ["AI & productivity", "Cloud & infrastructure", "Data & analytics", "Research software", "Finance", "People & HR", "Other"])
            tool_owner = s1.text_input("Internal owner")
            tool_cost = s2.number_input("Monthly cost", min_value=0.0, step=10.0)
            tool_currency = s1.selectbox("Currency", ["EUR", "GBP", "USD"])
            tool_renewal = s2.date_input("Renewal date")
            tool_seats = s1.number_input("Seats", min_value=1, value=1)
            tool_notice = s2.number_input("Cancellation notice (days)", min_value=0, value=30)
            tool_purpose = st.text_input("Business purpose")
            tool_status = st.selectbox("Status", ["Active", "Trial", "Cancelled"])
            if st.form_submit_button("Add to SaaS register"):
                if not tool_name.strip():
                    st.error("Enter a tool name.")
                else:
                    add_subscription(DB_PATH, {
                        "name": tool_name.strip(), "category": tool_category, "owner": tool_owner.strip(),
                        "monthly_cost": tool_cost, "currency": tool_currency, "renewal_date": str(tool_renewal),
                        "seats": tool_seats, "notice_days": tool_notice, "purpose": tool_purpose,
                        "status": tool_status,
                    })
                    record_event(DB_PATH, "saas.created", "SaaS", tool_name, "New SaaS record added")
                    webhook_result = send_make_event("saas.created", {"name": tool_name, "owner": tool_owner, "monthly_cost": tool_cost, "currency": tool_currency})
                    if webhook_result.get("sent"):
                        record_event(DB_PATH, "make.webhook_received", "Automation", tool_name, "Make.com webhook accepted the event; downstream scenario completion is not confirmed.")
                    elif os.environ.get("MAKE_WEBHOOK_URL"):
                        record_event(DB_PATH, "make.webhook_failed", "Automation", tool_name, str(webhook_result.get("reason", "Webhook failed")))
                    st.success("SaaS record saved.")
                    st.rerun()
    if not subscriptions.empty:
        st.markdown("**Renewal watch**")
        renewal_dates = pd.to_datetime(subscriptions["renewal_date"], errors="coerce")
        watch = subscriptions[(renewal_dates <= pd.Timestamp.today() + pd.Timedelta(days=60)) & renewal_dates.notna()]
        if watch.empty:
            st.success("No renewals due in the next 60 days.")
        else:
            st.warning(f"{len(watch)} tool(s) have a renewal within 60 days. Review usage, owner, seats and cancellation notice.")
            st.dataframe(watch[["name", "owner", "monthly_cost", "currency", "renewal_date", "notice_days", "status"]], hide_index=True, use_container_width=True)

with onboarding_tab:
    st.subheader("New joiner onboarding")
    st.caption("Create a structured checklist. This demo tracks tasks; it does not provision accounts or grant access.")
    with st.form("new_joiner"):
        person_name = st.text_input("New joiner's name")
        person_role = st.text_input("Role / team")
        person_start = st.date_input("Start date")
        person_manager = st.text_input("Hiring manager / buddy")
        if st.form_submit_button("Create onboarding plan"):
            if not person_name.strip() or not person_role.strip():
                st.error("Name and role are required.")
            else:
                created = create_onboarding(DB_PATH, person_name.strip(), person_role.strip(), str(person_start), person_manager.strip())
                record_event(DB_PATH, "onboarding.created", "People", person_name, f"Created {len(created)} onboarding tasks")
                webhook_result = send_make_event("onboarding.created", {"name": person_name, "role": person_role, "start_date": str(person_start), "manager": person_manager})
                if webhook_result.get("sent"):
                    record_event(DB_PATH, "make.webhook_received", "Automation", person_name, "Make.com webhook accepted the event; downstream scenario completion is not confirmed.")
                elif os.environ.get("MAKE_WEBHOOK_URL"):
                    record_event(DB_PATH, "make.webhook_failed", "Automation", person_name, str(webhook_result.get("reason", "Webhook failed")))
                st.success(f"Created {len(created)} onboarding tasks.")
                st.rerun()
    onboarding = list_onboarding(DB_PATH)
    if not onboarding.empty:
        st.dataframe(onboarding, hide_index=True, use_container_width=True)
        task_ids = onboarding["id"].astype(int).tolist()
        selected_task = st.selectbox("Select a task to update", task_ids, format_func=lambda task_id: f"#{task_id} — {onboarding.loc[onboarding['id'].eq(task_id), 'person_name'].iloc[0]}: {onboarding.loc[onboarding['id'].eq(task_id), 'task'].iloc[0]}")
        selected_row = onboarding[onboarding["id"].eq(selected_task)].iloc[0]
        with st.form("update_onboarding_task"):
            new_state = st.selectbox("Task status", ["Not started", "In progress", "Done"], index=["Not started", "In progress", "Done"].index(selected_row["status"]))
            task_owner = st.text_input("Task owner", str(selected_row["owner"] or ""))
            task_note = st.text_input("Completion / handover note", str(selected_row["notes"] or ""))
            if st.form_submit_button("Save task"):
                update_onboarding_task(DB_PATH, int(selected_task), new_state, task_owner, task_note)
                record_event(DB_PATH, "onboarding.task_updated", "People", str(selected_task), f"Status changed to {new_state}")
                send_make_event("onboarding.task_updated", {"task_id": int(selected_task), "status": new_state, "owner": task_owner})
                st.success("Task updated.")
                st.rerun()

with automation_tab:
    st.subheader("Automation connections")
    webhook_configured = bool(os.environ.get("MAKE_WEBHOOK_URL"))
    claude_configured = bool(os.environ.get("ANTHROPIC_API_KEY"))
    a1, a2 = st.columns(2)
    a1.metric("Make.com webhook", "Configured" if webhook_configured else "Not configured")
    a2.metric("Claude API", "Configured" if claude_configured else "Not configured")
    st.caption("Configure MAKE_WEBHOOK_URL and ANTHROPIC_API_KEY as environment variables on the machine running this app. Never commit API keys to GitHub.")
    st.code("PowerShell (current session):\n$env:MAKE_WEBHOOK_URL = \"https://hook.eu1.make.com/YOUR_WEBHOOK\"\n$env:ANTHROPIC_API_KEY = \"YOUR_API_KEY\"\npython -m streamlit run app.py", language="powershell")
    st.markdown("**How the Make.com connection works**")
    st.write("When configured, creating a SaaS record or onboarding plan sends a JSON event to your Make.com custom webhook. You still need to create and activate the scenario in your Make.com account.")
    events = list_events(DB_PATH, limit=100)
    if events.empty:
        st.info("No operational events recorded yet.")
    else:
        st.dataframe(events, hide_index=True, use_container_width=True)
        st.download_button("Export event log", events.to_csv(index=False).encode("utf-8"), "operations_event_log.csv", "text/csv")

with copilot_tab:
    st.subheader("AI operations assistant")
    st.caption("Uses Claude when ANTHROPIC_API_KEY is configured. The assistant prepares recommendations only; it cannot approve invoices, spend money or change vendor contracts.")
    snapshot = {
        "vendors": len(vendors), "invoices": len(invoices), "pending_invoices": pending_count,
        "overdue_invoices": overdue_count, "budget_exceptions": len(variances),
        "renewals_in_review_window": len(renewals), "data_quality_issues": len(quality),
        "saas_register": list_subscriptions(DB_PATH).to_dict(orient="records"),
        "onboarding_open_tasks": int((list_onboarding(DB_PATH)["status"] != "Done").sum()) if not list_onboarding(DB_PATH).empty else 0,
        "open_actions": int((all_actions["state"] != "Resolved").sum()) if not all_actions.empty else 0,
    }
    st.json(snapshot)
    question = st.text_area("What should the operations assistant review?", value="Prepare a concise weekly operations review. Identify the three most important risks, explain why they matter, and propose practical next actions with owners where known.")
    if st.button("Generate operations review", type="primary"):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            st.warning("Claude is not connected yet. Add ANTHROPIC_API_KEY to your local environment to enable live AI responses. No AI response has been fabricated.")
        else:
            with st.spinner("Preparing review with Claude..."):
                try:
                    answer = ask_claude(question, snapshot)
                    st.markdown(answer)
                    record_event(DB_PATH, "ai.review_generated", "AI operations", "Weekly review", "Claude generated an operations review")
                except Exception as exc:
                    st.error(f"Claude request failed: {exc}")

