from __future__ import annotations

import json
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
initialise_database()
st.title("LabOps Control")
st.caption("Finance and vendor-operations control prototype. All starter records are fictional demo data.")
vendors_raw, invoices_raw, usage_raw = load_data()
vendors, invoices, usage = prepare_data(vendors_raw, invoices_raw, usage_raw)

with st.sidebar:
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
            st.success("Action statuses saved.")
            st.rerun()
        st.download_button("Download action queue", all_actions.to_csv(index=False).encode("utf-8"),
                           "labops_action_queue.csv", "text/csv")

st.caption("Human review only: this prototype does not make payments, send supplier messages, or auto-approve invoices. SQLite storage is local to the app environment; hosted deployments need a persistent database volume or managed database.")
