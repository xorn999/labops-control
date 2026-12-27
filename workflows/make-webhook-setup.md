# Make.com webhook setup

This repository includes an outbound webhook client. It is not a live Make.com scenario until the owner configures and activates one.

## Configure Make.com
1. Create a new scenario in your Make.com account.
2. Add **Webhooks → Custom webhook** as the first module and create a webhook.
3. Copy the webhook URL. Keep it private.
4. Add the actions you want after the webhook, for example:
   - Route `onboarding.created` to a People/Notion task list.
   - Route `saas.created` to a SaaS review queue.
   - Send an alert to a designated operations channel.
5. Add filters based on the `event` field. The request body includes `event`, `occurred_at`, `source`, and `payload`.
6. Test with fictional data, inspect the received bundle, then activate the scenario.

## Connect the local app (PowerShell)
Set the URL only in the terminal session running Streamlit:

```powershell
$env:MAKE_WEBHOOK_URL = "https://hook.eu1.make.com/YOUR_PRIVATE_WEBHOOK"
python -m streamlit run app.py
```

The app can send these event types when the corresponding action occurs:
- `invoice.csv_imported`
- `invoice.register_saved`
- `vendor.register_saved`
- `saas.created`
- `onboarding.created`
- `onboarding.task_updated`
- `actions.updated`

If the variable is absent, the app records locally and does not send anything. Event payloads are operational metadata and counts, not full invoice or employee records. Review any downstream Make modules before adding more data fields.

## Safety and operations
- Never commit the webhook URL or credentials to GitHub.
- Use fictional data until the scenario's access controls and retention are reviewed.
- Add an approval step before any payment, contract change, account provisioning or external message.
- Monitor Make execution history and failures. A webhook HTTP success only confirms receipt, not completion of downstream modules.
