# S.A.N.T.O Binance AI Trader — Python FastAPI Backend

Secure, modular backend for the existing **Base44** S.A.N.T.O frontend. This repository contains **no frontend** and does not replace Base44. It provides REST APIs, persistent state, deterministic + optional AI analysis, an independent risk engine, paper trading, Binance Testnet/Live adapters, workers, and Render deployment configuration.

> Capital protection first. Paper mode is the default. Live trading and Futures are disabled by server configuration until explicitly authorized. No confidence score is a guarantee of profit.

## 1. Stack

Python 3.12+, FastAPI, Uvicorn, PostgreSQL, SQLAlchemy 2.x, Alembic, Pydantic v2, HTTPX, WebSockets, pandas/numpy, optional scikit-learn, PyJWT, Fernet, pytest. Redis is optional (not required for the first deployment).

## 2. Quick start (local)

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
# generate secrets (PowerShell):
python -c "import secrets,base64;from cryptography.fernet import Fernet;print('SANTO_SERVICE_TOKEN='+secrets.token_hex(32));print('EXCHANGE_CREDENTIALS_ENCRYPTION_KEY='+Fernet.generate_key().decode())"
```

Set `DATABASE_URL` to SQLite for local development (`sqlite+aiosqlite:///./santo.db`) or PostgreSQL for production. Then:

```powershell
$env:SANTO_SERVICE_TOKEN = "local-dev-token-at-least-24-chars"
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000/docs for Swagger UI, http://localhost:8000/health for health.

Run worker separately (optional locally):

```powershell
python -m app.workers.run
```

In development the API initializes tables automatically on startup. In production use Alembic:

```powershell
alembic upgrade head
```

## 3. Safety defaults

| Setting | Default |
|---|---|
| TRADING_MODE | PAPER |
| BINANCE_ENVIRONMENT | TESTNET |
| LIVE_TRADING_ENABLED | false |
| EXPLICIT_LIVE_AUTHORIZATION | false |
| FUTURES_ENABLED | false |
| AUTOMATIC_TRADING_ENABLED | false |
| WITHDRAWALS_ENABLED | false (hard rejected) |
| STARTING_PAPER_BALANCE | 50 |
| RISK_PER_TRADE_PERCENT | 0.25 |
| DAILY_LOSS_LIMIT_PERCENT | 1 |
| WEEKLY_LOSS_LIMIT_PERCENT | 3 |
| MAX_EXPOSURE_PERCENT | 20 |
| MAX_OPEN_POSITIONS | 3 |
| MAX_FUTURES_LEVERAGE | 1 |

Server-side hard ceilings (1% risk/trade, 2% daily, 6% weekly, 35% exposure, 6 positions) can never be exceeded even if a user requests looser values. Martingale is disabled globally.

## 4. Architecture

- `app/api` — REST gateway, response envelopes, pagination, ownership checks.
- `app/core` — security, RBAC, redacting structured logs, error types.
- `app/database` — SQLAlchemy models, Pydantic schemas, Alembic migrations.
- `app/exchange` — separate Spot/Futures adapters, signed REST requests, WebSocket stream, precision/notional validator.
- `app/intelligence` — indicators, strategy voting, market classifier, AI assessment, signal orchestration, optional ML.
- `app/risk` — independent risk engine, sizing, exposure, drawdown, trade validation.
- `app/execution` — controlled pipeline, paper fills, positions, protective orders, emergency stop, reconciliation.
- `app/services` — scanner, portfolio, performance, notifications, reporting.
- `app/workers` — trading/market/monitoring loops with persistent leases.

Execution pipeline: signal → freshness → connection → market info → sizing → risk → precision/notional → submit → response verification → position → protective order → monitoring → reconciliation → audit trail. No POST retry occurs with an unknown execution status; the order is reconciled with Binance by client order id first.

## 5. Testing

```powershell
pytest -v
```

Tests use SQLite and mocked Binance HTTP responses. They never execute real trades. See `docs/TEST_REPORT.md` for the report template and latest results.

## 6. Documentation

- `docs/BASE44_INTEGRATION.md` — how Base44 backend functions must call this API.
- `docs/RENDER_DEPLOYMENT.md` — GitHub → Render → PostgreSQL → verification.
- `docs/SECURITY.md` — secrets, permissions, CORS, audit, exchange key guidance.
- `docs/TROUBLESHOOTING.md` — common failures and remedies.
- `docs/TEST_REPORT.md` — test results and commands.
- `docs/IMPLEMENTATION_REPORT.md` — final delivery report, safety gates and deployment checklist.
- `docs/RUNTIME_SCAN.md` — real Uvicorn startup and HTTP endpoint scan results.
- Swagger: `/docs`, OpenAPI JSON: `/openapi.json`.

## 7. Required secrets

`SANTO_SERVICE_TOKEN`, `ALLOWED_ORIGINS`, `DATABASE_URL`, `JWT_JWKS_URL` (or `JWT_PUBLIC_KEY`, but never both), `JWT_ISSUER`, `EXCHANGE_CREDENTIALS_ENCRYPTION_KEY`. Optional: `JWT_AUDIENCE` (only for tokens with an `aud` claim), `AI_API_KEY`, `REDIS_URL`.

Binance credentials are connected per user through the authenticated backend API and encrypted at rest; do not configure shared Binance keys in Render.

Never place these in frontend code, `render.yaml`, GitHub, or chat messages.
