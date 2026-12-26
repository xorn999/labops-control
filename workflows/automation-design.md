# Daily operations review — automation design

This is an implementation plan for a future Make.com or equivalent workflow. The current repository runs the checks locally and does not claim to have a live Make connection.

## Proposed flow

1. **Trigger:** weekday schedule, or a new invoice/usage export arriving in a shared Drive folder.
2. **Collect:** read the latest vendor register, invoice export, and usage export.
3. **Validate:** check required columns, date formats, currency consistency, and unknown vendor IDs.
4. **Run checks:** duplicate invoice IDs, overdue unpaid invoices, usage/budget variances above 15%, and renewals inside 60 days.
5. **Human review:** create a review task for every high-priority exception. Do not auto-approve or pay anything.
6. **Report:** save a dated CSV action list and send a concise internal summary to the operations owner.
7. **Log:** record run time, input filenames, number of rows processed, exceptions, and errors.

## Suggested connections

- Google Drive: source files and dated reports.
- Make.com: schedule, file trigger, routing, and notifications.
- Python checks in this repository: deterministic validation and exception logic.
- Claude Skill in `../skills/finance-ops-review.md`: turn verified exceptions into a readable review note.

## Controls

- Use fictional/sample data in demos.
- Keep a human approval step before contacting a vendor or changing a payment status.
- Store API keys in environment variables, never in the repository.
- Keep an audit log of each run.
