from __future__ import annotations

import pandas as pd


def prepare_data(vendors: pd.DataFrame, invoices: pd.DataFrame, usage: pd.DataFrame):
    """Return safe copies with date and numeric columns converted."""
    vendors, invoices, usage = vendors.copy(), invoices.copy(), usage.copy()
    if "renewal_date" in vendors:
        vendors["renewal_date"] = pd.to_datetime(vendors["renewal_date"], errors="coerce")
    for column in ("invoice_date", "due_date"):
        if column in invoices:
            invoices[column] = pd.to_datetime(invoices[column], errors="coerce")
    for frame, column in ((vendors, "monthly_budget"), (invoices, "amount"), (usage, "usage_amount")):
        if column in frame:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return vendors, invoices, usage


def find_duplicate_invoices(invoices: pd.DataFrame) -> pd.DataFrame:
    """Find repeated invoice IDs; blank IDs are data-quality issues, not duplicates."""
    valid_ids = invoices["invoice_id"].notna() & invoices["invoice_id"].astype(str).str.strip().ne("")
    duplicates = invoices[valid_ids & invoices.duplicated(subset=["invoice_id"], keep=False)].copy()
    if not duplicates.empty:
        duplicates["issue"] = "Duplicate invoice ID"
    return duplicates


def find_budget_variances(vendors: pd.DataFrame, usage: pd.DataFrame, threshold: float = 0.15) -> pd.DataFrame:
    merged = usage.merge(
        vendors[["vendor_id", "vendor_name", "monthly_budget", "owner"]],
        on="vendor_id", how="left", validate="many_to_one"
    )
    merged["usage_amount"] = pd.to_numeric(merged["usage_amount"], errors="coerce")
    merged["monthly_budget"] = pd.to_numeric(merged["monthly_budget"], errors="coerce")
    valid_budget = merged["monthly_budget"].notna() & merged["monthly_budget"].gt(0)
    merged["variance_pct"] = pd.NA
    merged.loc[valid_budget, "variance_pct"] = (
        (merged.loc[valid_budget, "usage_amount"] - merged.loc[valid_budget, "monthly_budget"])
        / merged.loc[valid_budget, "monthly_budget"]
    )
    flagged = merged[merged["variance_pct"].abs() > threshold].copy()
    flagged["issue"] = flagged["variance_pct"].apply(
        lambda value: "Usage above monthly budget" if value > 0 else "Usage below monthly budget"
    )
    return flagged


def find_overdue_invoices(invoices: pd.DataFrame, as_of=None) -> pd.DataFrame:
    as_of = pd.Timestamp(as_of or pd.Timestamp.today().normalize())
    status = invoices["status"].fillna("").astype(str).str.strip().str.lower()
    overdue = invoices[invoices["due_date"].notna() & (invoices["due_date"] < as_of) & status.ne("paid")].copy()
    if not overdue.empty:
        overdue["issue"] = "Invoice overdue"
    return overdue


def find_upcoming_renewals(vendors: pd.DataFrame, as_of=None, days: int = 60) -> pd.DataFrame:
    as_of = pd.Timestamp(as_of or pd.Timestamp.today().normalize())
    end_date = as_of + pd.Timedelta(days=days)
    upcoming = vendors[
        vendors["renewal_date"].notna()
        & (vendors["renewal_date"] >= as_of)
        & (vendors["renewal_date"] <= end_date)
    ].copy()
    upcoming["days_to_renewal"] = (upcoming["renewal_date"] - as_of).dt.days
    return upcoming.sort_values("renewal_date")


def find_data_quality_issues(vendors: pd.DataFrame, invoices: pd.DataFrame, usage: pd.DataFrame) -> pd.DataFrame:
    """Return actionable data-quality exceptions before financial review."""
    issues = []

    def add(area, record, issue, details):
        issues.append({"area": area, "record": str(record), "issue": issue, "details": details})

    if vendors["vendor_id"].duplicated(keep=False).any():
        for vendor_id in vendors.loc[vendors["vendor_id"].duplicated(keep=False), "vendor_id"].dropna().unique():
            add("Vendor register", vendor_id, "Duplicate vendor ID", "Vendor IDs must be unique.")

    vendor_ids = set(vendors["vendor_id"].dropna().astype(str))
    for label, frame, id_col in (("Invoice", invoices, "vendor_id"), ("Usage", usage, "vendor_id")):
        for idx, row in frame.iterrows():
            vendor_id = row.get(id_col)
            if pd.isna(vendor_id) or str(vendor_id).strip() == "":
                add(label, row.get("invoice_id", idx), "Missing vendor ID", "Assign a vendor before processing.")
            elif str(vendor_id) not in vendor_ids:
                add(label, row.get("invoice_id", idx), "Unknown vendor ID", f"{vendor_id} is not in the vendor register.")

    for _, row in vendors.iterrows():
        if pd.isna(row.get("owner")) or str(row.get("owner")).strip() == "":
            add("Vendor register", row.get("vendor_id"), "Missing owner", "Assign an internal owner.")
        budget = pd.to_numeric(row.get("monthly_budget"), errors="coerce")
        if pd.isna(budget) or budget < 0:
            add("Vendor register", row.get("vendor_id"), "Invalid monthly budget", "Budget must be a non-negative number.")

    for _, row in invoices.iterrows():
        amount = pd.to_numeric(row.get("amount"), errors="coerce")
        if pd.isna(amount) or amount <= 0:
            add("Invoice", row.get("invoice_id"), "Invalid invoice amount", "Amount must be greater than zero.")
        for col in ("invoice_date", "due_date"):
            if pd.isna(row.get(col)):
                add("Invoice", row.get("invoice_id"), f"Missing or invalid {col.replace('_', ' ')}", "Check the source invoice.")

    for _, row in usage.iterrows():
        amount = pd.to_numeric(row.get("usage_amount"), errors="coerce")
        if pd.isna(amount) or amount < 0:
            add("Usage", f"{row.get('vendor_id')} / {row.get('month')}", "Invalid usage amount", "Usage must be a non-negative number.")

    # A vendor should not have multiple currencies in the same reporting data.
    currency_rows = []
    for label, frame in (("Invoice", invoices), ("Usage", usage)):
        if {"vendor_id", "currency"}.issubset(frame.columns):
            currency_rows.append(frame[["vendor_id", "currency"]].assign(source=label))
    if currency_rows:
        currencies = pd.concat(currency_rows, ignore_index=True)
        for vendor_id, group in currencies.dropna(subset=["vendor_id", "currency"]).groupby("vendor_id"):
            distinct = sorted(group["currency"].astype(str).str.upper().unique())
            if len(distinct) > 1:
                add("Finance data", vendor_id, "Inconsistent currencies", f"Found {', '.join(distinct)} across invoice and usage records.")

    return pd.DataFrame(issues, columns=["area", "record", "issue", "details"])


def build_action_list(vendors, invoices, usage, as_of=None, renewal_days: int = 60, threshold: float = 0.15):
    duplicates = find_duplicate_invoices(invoices)
    overdue = find_overdue_invoices(invoices, as_of)
    variances = find_budget_variances(vendors, usage, threshold)
    renewals = find_upcoming_renewals(vendors, as_of, renewal_days)

    actions = []
    for _, row in duplicates.drop_duplicates("invoice_id").iterrows():
        actions.append({"priority": "High", "area": "Accounts payable", "item": row["invoice_id"], "action": "Check whether this invoice was submitted twice."})
    for _, row in overdue.iterrows():
        actions.append({"priority": "High", "area": "Accounts payable", "item": row["invoice_id"], "action": f"Confirm payment status with {row['vendor_id']}."})
    for _, row in variances.iterrows():
        actions.append({"priority": "Medium", "area": "Usage / budget", "item": row["vendor_name"], "action": f"Review {row['month']} usage: {row['variance_pct']:.0%} versus monthly budget."})
    for _, row in renewals.iterrows():
        actions.append({"priority": "Medium", "area": "Vendor renewal", "item": row["vendor_name"], "action": f"Review contract and usage; renewal in {row['days_to_renewal']} days."})
    for _, row in find_data_quality_issues(vendors, invoices, usage).iterrows():
        priority = "High" if row["issue"] in {
            "Unknown vendor ID", "Invalid invoice amount", "Inconsistent currencies",
            "Duplicate vendor ID", "Missing vendor ID",
        } else "Medium"
        actions.append({
            "priority": priority,
            "area": row["area"],
            "item": row["record"],
            "action": f"{row['issue']}: {row['details']}",
        })
    return pd.DataFrame(actions, columns=["priority", "area", "item", "action"])


def finance_summary(vendors, invoices, usage, as_of=None) -> str:
    actions = build_action_list(vendors, invoices, usage, as_of)
    total = pd.to_numeric(invoices["amount"], errors="coerce").sum()
    duplicate_count = len(find_duplicate_invoices(invoices)["invoice_id"].drop_duplicates())
    overdue_count = len(find_overdue_invoices(invoices, as_of))
    variance_count = len(find_budget_variances(vendors, usage))
    renewal_count = len(find_upcoming_renewals(vendors, as_of))
    quality_count = len(find_data_quality_issues(vendors, invoices, usage))
    return (
        "Operations finance check\n"
        f"Invoice value in sample: €{total:,.2f}\n"
        f"Duplicate invoice IDs: {duplicate_count}\n"
        f"Overdue unpaid invoices: {overdue_count}\n"
        f"Usage/budget exceptions: {variance_count}\n"
        f"Renewals in next 60 days: {renewal_count}\n"
        f"Data-quality issues: {quality_count}\n"
        f"Open actions: {len(actions)}\n\n"
        "This is a review queue, not an automatic payment or approval decision. "
        "A person should verify each exception before taking action."
    )
