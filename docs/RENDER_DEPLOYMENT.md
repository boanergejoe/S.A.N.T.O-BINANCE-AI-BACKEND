# Render deployment guide

`render.yaml` defines one web service, one background worker, and one managed PostgreSQL database. Secrets are marked `sync: false` and must be set in Render dashboard (or via Render CLI). The blueprint never contains real credentials.

## 1. GitHub repository

```powershell
cd santo-binance-trader
git init
git add .
git commit -m "S.A.N.T.O backend initial implementation"
git remote add origin https://github.com/<your-account>/santo-binance-trader.git
git push -u origin main
```

Ensure `.env`, `*.db`, secrets and Binance keys are **not** committed (`.gitignore`).

## 2. Create services from blueprint

Render Dashboard → **New Blueprint Instance** → select the repository → `render.yaml` → **Apply**. This creates:

- `santo-backend-web` (Docker, health check `/health`).
- `santo-backend-worker` (Docker, runs `python -m app.workers.run`).
- `santo-postgres` (PostgreSQL 16).

Both services run `alembic upgrade head` before start.

## 3. Environment variables

Generate secrets locally (do not paste them into chat):

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set in **both** web and worker services:

- `DATABASE_URL` — automatically injected from the managed database.
- `SANTO_SERVICE_TOKEN` — same value configured in Base44 backend functions.
- `EXCHANGE_CREDENTIALS_ENCRYPTION_KEY` — Fernet key. Changing it invalidates stored credentials.
- `JWT_PUBLIC_KEY` or `JWT_JWKS_URL` — Base44 identity token verification.
- `JWT_AUDIENCE`, `JWT_ISSUER` — if used by your identity provider.
- `ALLOWED_ORIGINS` — exact Base44 origins, e.g. `https://santo-trade-pulse.base44.app`. Required in **both** services by production config validation.

Optional: `AI_PROVIDER=OPENAI_COMPATIBLE`, `AI_API_KEY`, `AI_MODEL`, `AI_BASE_URL`, `REDIS_URL`, `BINANCE_API_KEY`, `BINANCE_API_SECRET`.

Keep safety values on the web and worker: `TRADING_MODE=PAPER`, `BINANCE_ENVIRONMENT=TESTNET`, `LIVE_TRADING_ENABLED=false`, `FUTURES_ENABLED=false`, `AUTOMATIC_TRADING_ENABLED=false`, `RUN_BACKGROUND_WORKERS=false` for web (workers run in the worker service).

## 4. Verify deployment

1. Wait for web service `Live`.
2. Open `https://santo-backend-web.onrender.com/health` and confirm `{"status":"success","data":{"status":"ok",...}}`.
3. Check `/docs` for OpenAPI UI.
4. Test unauthorized request: `GET /api/v1/portfolio` without headers must return 401.
5. Test authorized request with the Base44 assertion described in `BASE44_INTEGRATION.md`.
6. Check worker logs for `Trading worker started`.
7. Only then configure `SANTO_BACKEND_URL` and `SANTO_SERVICE_TOKEN` in Base44 backend functions.

## 5. Migrations

The start commands apply migrations automatically. Manual run:

```powershell
alembic upgrade head
alembic current
```

Do not use `init_db()` in production; it bypasses versioned migrations.

## 6. Enabling Testnet or Live later

1. Paper mode fully validated.
2. Create **separate** Binance API keys with trading permission only, IP-whitelisted, no withdrawals.
3. Store via `POST /api/v1/exchange/connect` and verify with `/verify`.
4. Switch `TRADING_MODE=TESTNET` (still no real money).
5. For live Spot only after operational validation: set `LIVE_TRADING_ENABLED=true`, `EXPLICIT_LIVE_AUTHORIZATION=true`, `TRADING_MODE=LIVE`, `BINANCE_ENVIRONMENT=PRODUCTION`, then restart and re-verify.
6. Futures remains `FUTURES_ENABLED=false` until separately validated; leverage is capped at 1x.
