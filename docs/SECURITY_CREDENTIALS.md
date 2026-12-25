# Credential security

## Never commit

| Path | Contents |
|------|----------|
| `backend/.env` | Fernet key, tokens, warehouse paths |
| `backend/app/data/local_secrets.json` | Plain-text integration secrets (local dev) |
| `backend/data/databricks_credentials.json.enc` | Encrypted PATs |
| `backend/data/databricks_connections.json` | Connection registry |
| `**/creds.json` | Live validation credentials |

Use the matching `*.example.json` files as templates.

## Production (Databricks App)

- `USE_LOCAL_SECRETS=false` — secrets in Databricks Secret Scopes only
- `DATABRICKS_JSON_BOOTSTRAP=false` — no JSON credential bootstrap
- Rotate any token that was ever committed to git or pushed to a remote

## If GitHub push protection blocked you

1. Rotate **all** Databricks PATs and passwords that appeared in git history
2. Ensure sensitive files are gitignored (see root `.gitignore`)
3. Rewrite history or recreate the initial commit without secret files
4. Push again — do **not** use GitHub “unblock secret” for live tokens

## Local setup

```powershell
Copy-Item backend/.env.example backend/.env
Copy-Item backend/app/data/local_secrets.json.example backend/app/data/local_secrets.json
# Edit both files with your values — never commit them
```
