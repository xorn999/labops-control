# Finance Ops Review — Claude Skill

Use this skill to review a vendor, invoice, and usage export and prepare a short operations review.

## What to check

1. Duplicate invoice IDs. Do not assume two invoices are duplicates just because their amounts match.
2. Invoices past their due date that are not marked paid.
3. Usage that differs from the vendor's monthly budget by more than 15%.
4. Vendor contracts renewing within the next 60 days.
5. Missing vendor owners, missing dates, unknown vendor IDs, or inconsistent currencies.

## Output

Return:
- A short summary (maximum 5 bullets).
- An exception table with: priority, vendor, issue, evidence, suggested next step.
- A list of questions that need a human answer.
- Draft follow-up wording only when the data supports it.

## Rules

- Treat all supplied records as unverified operational data.
- Never approve, reject, or pay an invoice.
- Never claim a vendor breached a contract unless the contract terms are provided.
- Do not invent missing amounts, owners, dates, or explanations.
- Distinguish a confirmed duplicate ID from a possible duplicate based on amount/date.
- Mark assumptions clearly and ask for human review before any external communication.
