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

The blueprint sets these non-secret values in **both** services automatically:

- `DATABASE_URL` — injected from the managed PostgreSQL database.
- `ALLOWED_ORIGINS` — exact Base44 origin, `https://santo-trade-pulse.base44.app`. Production config validation requires it.
- `JWT_JWKS_URL` — Clerk JWKS endpoint, `https://discrete-raccoon-2047.clerk.accounts.dev/.well-known/jwks.json`.
- `JWT_ALGORITHM=RS256`.
- `JWT_ISSUER` — matches the token `iss` claim: `https://discrete-raccoon-2047.clerk.accounts.dev`.

Set these secrets in **both** web and worker dashboards:

- `SANTO_SERVICE_TOKEN` — same value configured in Base44 backend functions.
- `EXCHANGE_CREDENTIALS_ENCRYPTION_KEY` — Fernet key. Changing it invalidates stored credentials.

Do not set `JWT_PUBLIC_KEY`: it takes precedence and would bypass Clerk JWKS. If you switch to a PEM key instead, set `JWT_PUBLIC_KEY` only (with PEM headers or literal `\n` escapes) and remove `JWT_JWKS_URL`. `JWT_AUDIENCE` must be set only when your tokens include an `aud` claim; default Clerk session tokens do **not**, so leave it empty or setting it would reject valid tokens.

Optional: `AI_PROVIDER=OPENAI_COMPATIBLE`, `AI_API_KEY`, `AI_MODEL`, `AI_BASE_URL`, `REDIS_URL`.
Binance credentials are entered per user through the authenticated Base44 backend function and stored encrypted; do not add a shared Binance key to Render.

Keep safety values on the web and worker: `TRADING_MODE=PAPER`, `BINANCE_ENVIRONMENT=TESTNET`, `LIVE_TRADING_ENABLED=false`, `EXPLICIT_LIVE_AUTHORIZATION=false`, `WITHDRAWALS_ENABLED=false`, `FUTURES_ENABLED=false`, `AUTOMATIC_TRADING_ENABLED=false`. Use `RUN_BACKGROUND_WORKERS=false` on web (workers run in the worker service).

## 4. Verify deployment

1. Wait for web service `Live`.
2. Open `<Render web service URL>/health` and confirm `status=ok`, `environment=production`, and `database=connected`.
   If health reports `environment=development`, set `ENVIRONMENT=production` in the Render web and worker environments before continuing.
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
