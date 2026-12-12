# Deploy to Azure Functions

1. Create Function App (Python 3.11, Linux, Consumption).
2. Set app settings: `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`, `TEAMS_WEBHOOK_URL`, `AZURE_STORAGE_CONNECTION_STRING`, ticketing envs.
3. Set `config.yaml`: `state.backend: azure_table`, `ticketing.adapter: servicenow` (or github).
4. Deploy: `func azure functionapp publish <app-name>` (from `azure_function/` with `src/` and `config.yaml` included).
5. Verify timer trigger in portal; check Application Insights logs.

## ServiceNow
Set adapter `servicenow` and env `SERVICENOW_INSTANCE`, `SERVICENOW_USERNAME`, `SERVICENOW_PASSWORD`.