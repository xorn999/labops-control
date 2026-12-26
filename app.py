from pathlib import Path
import sys

import pandas as pd
import streamlit as st

ROOT = Path(__file__).parent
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

st.set_page_config(page_title="LabOps Control", page_icon="📊", layout="wide")
st.title("LabOps Control")
st.caption("A finance and vendor-control prototype for a growing AI / research team. All records shown are fictional demo data.")

vendors = pd.read_csv(ROOT / "data" / "vendors.csv")
invoices = pd.read_csv(ROOT / "data" / "invoices.csv")
usage = pd.read_csv(ROOT / "data" / "usage.csv")
vendors, invoices, usage = prepare_data(vendors, invoices, usage)

with st.sidebar:
    st.header("Review settings")
    as_of = st.date_input("Review date", value=pd.Timestamp.today().date())
    renewal_window = st.slider("Renewal window (days)", 15, 120, 60)
    variance_threshold = st.slider("Budget variance threshold (%)", 0, 50, 15, 5) / 100

# Keep the selected review date consistent across checks.
duplicates = find_duplicate_invoices(invoices)
overdue = find_overdue_invoices(invoices, as_of)
variances = find_budget_variances(vendors, usage, variance_threshold)
renewals = find_upcoming_renewals(vendors, as_of, renewal_window)
quality_issues = find_data_quality_issues(vendors, invoices, usage)
actions = build_action_list(vendors, invoices, usage, as_of, renewal_window, variance_threshold)

c1, c2, c3, c4 = st.columns(4)
c1.metric("Vendors", len(vendors))
c2.metric("Invoice value", f"€{invoices['amount'].sum():,.0f}")
c3.metric("Exceptions", len(duplicates.drop_duplicates("invoice_id")) + len(overdue) + len(variances))
c4.metric("Data-quality issues", len(quality_issues))

st.subheader("Where the money is going")
spend = invoices.groupby("vendor_id", as_index=False)["amount"].sum().merge(vendors[["vendor_id", "vendor_name"]], on="vendor_id")
spend = spend.sort_values("amount", ascending=False)
left, right = st.columns([1.2, 1])
with left:
    st.bar_chart(spend.set_index("vendor_name")["amount"])
with right:
    st.dataframe(spend[["vendor_name", "amount"]].rename(columns={"vendor_name": "Vendor", "amount": "Invoice total (€)"}), hide_index=True, use_container_width=True)

st.subheader("Things worth checking")
tabs = st.tabs(["Duplicate invoices", "Overdue invoices", "Usage vs budget", "Renewals", "Data quality"])
with tabs[0]:
    st.dataframe(duplicates, hide_index=True, use_container_width=True)
with tabs[1]:
    st.dataframe(overdue, hide_index=True, use_container_width=True)
with tabs[2]:
    if not variances.empty:
        display = variances.copy()
        display["variance_pct"] = display["variance_pct"].map(lambda x: f"{x:.1%}")
        st.dataframe(display, hide_index=True, use_container_width=True)
    else:
        st.success("No usage/budget exceptions in this sample.")
with tabs[3]:
    st.dataframe(renewals, hide_index=True, use_container_width=True)
with tabs[4]:
    if quality_issues.empty:
        st.success("No data-quality issues found in the sample.")
    else:
        st.dataframe(quality_issues, hide_index=True, use_container_width=True)

st.subheader("Action queue")
if actions.empty:
    st.success("No open actions for this review date.")
else:
    st.dataframe(actions, hide_index=True, use_container_width=True)
    st.download_button("Download action list", actions.to_csv(index=False).encode("utf-8"), "ops_action_list.csv", "text/csv")

st.subheader("Finance review note")
st.code(finance_summary(vendors, invoices, usage, as_of), language="text")
st.caption("The tool flags items for human review. It does not approve invoices, send payments, or contact vendors.")
