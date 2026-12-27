# LabOps Control — operating model

## Why this project exists
An independent portfolio demonstration of how an AI-first, research-led company could coordinate internal operations as it scales. It is inspired by public descriptions of Helical's business and role requirements; it is not connected to Helical and does not represent its internal processes.

## Workflows in the current prototype
- Finance: invoice register, CSV import, duplicate and overdue checks, budget variance and review queue.
- Suppliers and SaaS: owner, purpose, seats, monthly cost, renewal and notice period.
- People: new joiner checklist with task owners, statuses and notes.
- Automation: local event log and optional outbound Make.com custom webhook.
- AI: optional Claude API operations review using a deliberately limited operational snapshot.
- Governance: human review before payments, approvals, access changes or supplier communications.

## Suggested operating cadence
- Daily: review overdue invoices, high-priority actions and failed automation events.
- Weekly: review SaaS usage and spend, new joiner blockers, upcoming renewals and unresolved exceptions.
- Monthly: reconcile vendor costs to budgets, confirm owners and purposes, review access and renewal decisions.

## Metrics to monitor
- Invoice exception rate = invoices with one or more flagged issues / invoices reviewed.
- Onboarding completion = completed onboarding tasks / all tasks due by the review date.
- SaaS ownership coverage = active subscriptions with a named owner / active subscriptions.
- Renewal readiness = renewals with a documented decision before notice deadline / renewals due.
- Action ageing = days since an action was created and remains unresolved.

Do not aggregate different currencies without an approved exchange-rate source. Do not report projected savings as realised savings.
