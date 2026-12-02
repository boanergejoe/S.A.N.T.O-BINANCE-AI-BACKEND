# Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `401 UNAUTHENTICATED` | Missing service token or assertion | Send `X-Santo-Service-Token` and a fresh signed `X-Santo-User-Assertion` from Base44 backend code. |
| `403 FORBIDDEN` on settings/risk/bot | Role in assertion is `USER` | Sign `role: "OPERATOR"` or `"ADMIN"` only from trusted backend code. |
| `403 FORBIDDEN` on order | Risk engine rejection | Check `error.details.checks` and `/api/v1/risk/report`. Do not loosen risk to force execution. |
| `409 EMERGENCY_STOP_ACTIVE` | Emergency stop persisted | `POST /api/v1/bot/reset-emergency-stop` with explicit `authorization`, then `POST /start`. |
| `503 NOT_CONFIGURED` on exchange connect | Missing encryption key | Set `EXCHANGE_CREDENTIALS_ENCRYPTION_KEY` on web and worker, restart. |
| `503 DATA_UNAVAILABLE` | Binance public data unavailable/stale | Retry later; signals are not generated without fresh data. Check Binance status and egress network. |
| `422` with `VALIDATION_ERROR` | Bad request schema | Check `error.details.errors`; symbol must be like `BTCUSDT`, quantities positive decimals. |
| `429 RATE_LIMITED` | In-memory limiter hit | Reduce polling; for multiple instances add shared rate limiting via `REDIS_URL`. |
| Health degraded | DB unreachable | Verify `DATABASE_URL`, PostgreSQL status, and migrations (`alembic upgrade head`). |
| Worker not trading | `automatic_trading_enabled=false` or bot PAUSED/EMERGENCY_STOP | Update settings via Base44 backend function, reset emergency stop, then start. |
| Orders remain `UNKNOWN` | Submission timeout with uncertain fill | Reconciliation queries Binance by `newClientOrderId`; inspect audit logs before any manual action. |
| Futures endpoint returns `FUTURES_DISABLED` | Futures gate closed | Validate futures separately, then set `FUTURES_ENABLED=true` plus explicit live authorization server-side. |
| `alembic` autogenerate shows spurious changes | Type differences | Review generated revision before applying; do not auto-commit migrations blindly. |

## Debug commands

```powershell
pytest -v
alembic current
alembic upgrade head
curl http://localhost:8000/health
```
