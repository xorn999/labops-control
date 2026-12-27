from __future__ import annotations

import json
import os
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


ONBOARDING_TEMPLATE = [
    ("Confirm role scope, objectives and first-week priorities", "Hiring manager"),
    ("Prepare laptop, accounts and required access", "IT / system owner"),
    ("Share company overview, policies and security guidance", "People / manager"),
    ("Schedule team introductions and key stakeholder meetings", "Hiring manager"),
    ("Review tools, recurring processes and documentation", "Buddy"),
    ("Agree 30-day goals and first check-in", "Hiring manager"),
]


def _connect(db_path):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def initialise_hub(db_path):
    with _connect(db_path) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            category TEXT,
            owner TEXT,
            monthly_cost REAL NOT NULL DEFAULT 0,
            currency TEXT NOT NULL DEFAULT 'EUR',
            renewal_date TEXT,
            seats INTEGER NOT NULL DEFAULT 1,
            notice_days INTEGER NOT NULL DEFAULT 30,
            purpose TEXT,
            status TEXT NOT NULL DEFAULT 'Active',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS onboarding_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_name TEXT NOT NULL,
            role TEXT NOT NULL,
            start_date TEXT,
            manager TEXT,
            task TEXT NOT NULL,
            owner TEXT,
            status TEXT NOT NULL DEFAULT 'Not started',
            notes TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS operations_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            area TEXT,
            subject TEXT,
            details TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")


def list_subscriptions(db_path):
    with _connect(db_path) as conn:
        return pd.read_sql_query("SELECT * FROM subscriptions ORDER BY status, renewal_date, name", conn)


def add_subscription(db_path, record):
    with _connect(db_path) as conn:
        conn.execute(
            """INSERT INTO subscriptions
            (name,category,owner,monthly_cost,currency,renewal_date,seats,notice_days,purpose,status)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(name) DO UPDATE SET category=excluded.category, owner=excluded.owner,
            monthly_cost=excluded.monthly_cost, currency=excluded.currency,
            renewal_date=excluded.renewal_date, seats=excluded.seats,
            notice_days=excluded.notice_days, purpose=excluded.purpose, status=excluded.status""",
            tuple(record.get(k) for k in ("name","category","owner","monthly_cost","currency","renewal_date","seats","notice_days","purpose","status")),
        )


def list_onboarding(db_path):
    with _connect(db_path) as conn:
        return pd.read_sql_query(
            "SELECT * FROM onboarding_tasks ORDER BY start_date DESC, person_name, id", conn
        )


def create_onboarding(db_path, person_name, role, start_date, manager):
    created = []
    with _connect(db_path) as conn:
        for task, default_owner in ONBOARDING_TEMPLATE:
            owner = manager if default_owner in ("Hiring manager", "People / manager") and manager else default_owner
            cur = conn.execute(
                """INSERT INTO onboarding_tasks
                (person_name,role,start_date,manager,task,owner,status)
                VALUES (?,?,?,?,?,?, 'Not started')""",
                (person_name, role, start_date, manager, task, owner),
            )
            created.append(cur.lastrowid)
    return created


def update_onboarding_task(db_path, task_id, status, owner, notes):
    if status not in {"Not started", "In progress", "Done"}:
        raise ValueError("Invalid onboarding status.")
    with _connect(db_path) as conn:
        conn.execute(
            """UPDATE onboarding_tasks SET status=?, owner=?, notes=?, updated_at=CURRENT_TIMESTAMP
            WHERE id=?""",
            (status, owner, notes, task_id),
        )


def record_event(db_path, event_type, area, subject, details):
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO operations_events(event_type,area,subject,details) VALUES(?,?,?,?)",
            (event_type, area, subject, details),
        )


def list_events(db_path, limit=100):
    with _connect(db_path) as conn:
        return pd.read_sql_query(
            "SELECT * FROM operations_events ORDER BY id DESC LIMIT ?",
            conn, params=(int(limit),),
        )


def send_make_event(event_type, payload):
    """Send an event to a user-owned Make.com custom webhook, if configured."""
    url = os.environ.get("MAKE_WEBHOOK_URL", "").strip()
    if not url:
        return {"sent": False, "reason": "MAKE_WEBHOOK_URL is not configured"}
    body = json.dumps({
        "event": event_type,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "source": "labops-control",
        "payload": payload,
    }).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return {"sent": 200 <= response.status < 300, "status": response.status}
    except (urllib.error.URLError, TimeoutError) as exc:
        return {"sent": False, "reason": str(exc)}


def ask_claude(question, operational_snapshot):
    """Call Anthropic Messages API. API key is read from the runtime environment only."""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY is not configured.")
    model = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5-20250929")
    prompt = (
        "You are an operations analyst assistant for a fictional AI-biotech company. "
        "Use only the supplied operational snapshot. Do not invent facts, savings, owners, "
        "or completed actions. Separate observations from assumptions. Prioritise risks, "
        "recommend practical next steps, and state when human review is required. "
        "Do not give scientific or clinical recommendations.\n\n"
        f"Operational snapshot:\n{json.dumps(operational_snapshot, default=str, indent=2)}\n\n"
        f"Request:\n{question}"
    )
    body = json.dumps({
        "model": model,
        "max_tokens": 1400,
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")
    request = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=body,
        headers={
            "content-type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Anthropic API returned HTTP {exc.code}: {detail[:500]}") from exc
    text_blocks = [block.get("text", "") for block in result.get("content", []) if block.get("type") == "text"]
    if not text_blocks:
        raise RuntimeError("The API returned no text response.")
    return "\n\n".join(text_blocks)
