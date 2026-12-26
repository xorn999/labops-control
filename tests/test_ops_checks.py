import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ops_checks import (  # noqa: E402
    find_budget_variances,
    find_data_quality_issues,
    find_duplicate_invoices,
    find_overdue_invoices,
    find_upcoming_renewals,
    prepare_data,
)


def load_sample():
    vendors = pd.read_csv(ROOT / "data" / "vendors.csv")
    invoices = pd.read_csv(ROOT / "data" / "invoices.csv")
    usage = pd.read_csv(ROOT / "data" / "usage.csv")
    return prepare_data(vendors, invoices, usage)


def test_duplicate_invoice_is_flagged():
    _, invoices, _ = load_sample()
    result = find_duplicate_invoices(invoices)
    assert "MF-2026-1201" in result["invoice_id"].values


def test_blank_invoice_ids_are_not_treated_as_duplicates():
    invoices = pd.DataFrame({"invoice_id": ["", "", "A-1"]})
    assert find_duplicate_invoices(invoices).empty


def test_overdue_unpaid_invoice_is_flagged():
    _, invoices, _ = load_sample()
    result = find_overdue_invoices(invoices, "2026-12-26")
    assert "NC-2026-1201" in result["invoice_id"].values


def test_paid_invoice_is_not_overdue():
    _, invoices, _ = load_sample()
    result = find_overdue_invoices(invoices, "2026-12-26")
    assert "MF-2026-1201" not in result["invoice_id"].values


def test_renewal_window_uses_review_date():
    vendors, _, _ = load_sample()
    result = find_upcoming_renewals(vendors, "2026-12-26", days=60)
    assert "V006" in result["vendor_id"].values


def test_renewal_outside_window_is_not_included():
    vendors, _, _ = load_sample()
    result = find_upcoming_renewals(vendors, "2026-12-26", days=3)
    assert set(result["vendor_id"]) == {"V006"}


def test_budget_variance_flags_above_threshold():
    vendors, _, usage = load_sample()
    result = find_budget_variances(vendors, usage, threshold=0.15)
    assert set(result["vendor_id"]) == {"V002"}


def test_budget_threshold_can_be_changed():
    vendors, _, usage = load_sample()
    result = find_budget_variances(vendors, usage, threshold=0.03)
    assert "V001" in result["vendor_id"].values


def test_zero_budget_does_not_create_infinite_variance():
    vendors, _, usage = load_sample()
    vendors.loc[0, "monthly_budget"] = 0
    result = find_budget_variances(vendors, usage)
    assert not result["vendor_id"].eq("V001").any()


def test_unknown_vendor_is_a_data_quality_issue():
    vendors, invoices, usage = load_sample()
    invoices.loc[0, "vendor_id"] = "MISSING"
    result = find_data_quality_issues(vendors, invoices, usage)
    assert "Unknown vendor ID" in result["issue"].values


def test_inconsistent_currency_is_a_data_quality_issue():
    vendors, invoices, usage = load_sample()
    usage.loc[0, "currency"] = "USD"
    result = find_data_quality_issues(vendors, invoices, usage)
    assert "Inconsistent currencies" in result["issue"].values


def test_invalid_invoice_amount_is_a_data_quality_issue():
    vendors, invoices, usage = load_sample()
    invoices.loc[0, "amount"] = -10
    result = find_data_quality_issues(vendors, invoices, usage)
    assert "Invalid invoice amount" in result["issue"].values


def test_clean_sample_has_no_data_quality_issues():
    vendors, invoices, usage = load_sample()
    assert find_data_quality_issues(vendors, invoices, usage).empty



def test_data_quality_issues_are_added_to_action_queue():
    from ops_checks import build_action_list

    vendors, invoices, usage = load_sample()
    invoices.loc[0, "vendor_id"] = "UNKNOWN"
    actions = build_action_list(vendors, invoices, usage, "2026-12-26")
    assert actions["action"].str.contains("Unknown vendor ID").any()
