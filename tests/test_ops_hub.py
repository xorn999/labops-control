import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ops_hub import (
    add_subscription,
    create_onboarding,
    initialise_hub,
    list_onboarding,
    list_subscriptions,
    update_onboarding_task,
)


def test_subscription_upsert(tmp_path):
    db = tmp_path / "test.sqlite3"
    initialise_hub(db)
    add_subscription(db, {
        "name": "Demo SaaS", "category": "AI", "owner": "Ops",
        "monthly_cost": 25, "currency": "EUR", "renewal_date": "2027-03-01",
        "seats": 3, "notice_days": 30, "purpose": "Testing", "status": "Active",
    })
    add_subscription(db, {
        "name": "Demo SaaS", "category": "AI", "owner": "Finance",
        "monthly_cost": 30, "currency": "EUR", "renewal_date": "2027-04-01",
        "seats": 4, "notice_days": 30, "purpose": "Updated", "status": "Active",
    })
    result = list_subscriptions(db)
    assert len(result) == 1
    assert result.iloc[0]["monthly_cost"] == 30
    assert result.iloc[0]["owner"] == "Finance"


def test_onboarding_template_and_status_update(tmp_path):
    db = tmp_path / "test.sqlite3"
    initialise_hub(db)
    ids = create_onboarding(db, "Alex Example", "Research Engineer", "2027-01-15", "Taylor")
    assert len(ids) == 6
    tasks = list_onboarding(db)
    assert len(tasks) == 6
    update_onboarding_task(db, ids[0], "Done", "Taylor", "Completed")
    updated = list_onboarding(db)
    assert updated.loc[updated["id"].eq(ids[0]), "status"].iloc[0] == "Done"


def test_invalid_onboarding_status_rejected(tmp_path):
    db = tmp_path / "test.sqlite3"
    initialise_hub(db)
    task_id = create_onboarding(db, "Alex Example", "Research Engineer", "2027-01-15", "Taylor")[0]
    try:
        update_onboarding_task(db, task_id, "Approved", "Taylor", "")
    except ValueError as exc:
        assert "Invalid" in str(exc)
    else:
        raise AssertionError("Invalid status should be rejected")
