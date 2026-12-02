# S.A.N.T.O Binance AI Trader — implementation report

Date: 2026-12-01
Project root: `E:\Binance\santo-binance-trader`
Frontend: unchanged Base44 app (this deliverable is backend-only).

## 1. What is complete

| Layer | Delivered |
|---|---|
| API | FastAPI app with `/docs`, `/openapi.json`, public `/health`, consistent `{status,data,meta}` envelopes, pagination, ownership checks, RBAC, strict CORS and structured error responses. |
| Identity | `SANTO_SERVICE_TOKEN` plus signed short-lived Base44 user assertions (HS256). Optional RS256/JWKS identity-token verification. Raw user IDs from bodies/queries are never trusted. |
| Database | SQLAlchemy 2.x async models for users, settings, bot state, signals, orders, positions, trades, risk events, audit logs, notifications, exchange connections, idempotency records, paper accounts and worker leases. Alembic environment and initial migration included. |
| Exchange | Separate Binance Spot and USDⓈ-M Futures adapters, signed REST client, exchangeInfo precision/notional validation, client order IDs, reconciliation by `clientOrderId`, and WebSocket market stream. Verified endpoints: Spot Testnet `testnet.binance.vision`, Spot Production `api.binance.com`, Futures Demo `demo-fapi.binance.com`, Futures Production `fapi.binance.com`, Futures Demo WS `wss://demo-fstream.binance.com`. |
| Intelligence | Indicators, deterministic strategy voting, market classifier, signal generator, optional OpenAI-compatible AI assessment (`AI_PROVIDER=NONE` by default), and optional scikit-learn module. No fabricated prices or confidence claims. |
| Risk | Independent risk manager with immutable server ceilings, fresh-signal enforcement, drawdown checks, exposure/position limits, Decimal position sizing, stop-side validation, fee/slippage accounting and minimum-notional rejection. AI cannot bypass these checks. |
| Execution | Controlled order pipeline, idempotency, paper fills with realistic fees/slippage, position tracking, local protective-order monitoring, persistent emergency stop with explicit reset, protective-failure escalation and audit trail. |
| Workers | Trading state machine, market scanner, position monitor and worker runner with persistent, expiring leases. |
| Services | Portfolio valuation, performance metrics, market scanner, notifications and strategy reports. |
| Deployment | `Dockerfile` (python:3.12-slim, non-root), `render.yaml` (web + worker + PostgreSQL), `.env.example`, Alembic startup migration command. |
| Tests | 46 automated tests using SQLite and mocked Binance HTTP responses. Zero live trades. |

## 2. Intentionally disabled or not enabled by default

- **Live Spot trading:** blocked by `TRADING_MODE=PAPER`, `LIVE_TRADING_ENABLED=false` and `EXPLICIT_LIVE_AUTHORIZATION=false`.
- **Futures trading:** blocked by `FUTURES_ENABLED=false`; leverage is capped at 1x in this release. Futures code is present but unreachable until all gates are explicitly changed.
- **Withdrawals:** always rejected by configuration validation (`WITHDRAWALS_ENABLED=false`).
- **Automatic trading:** `AUTOMATIC_TRADING_ENABLED=false`; API/manual paper flow is the supported path.
- **AI provider:** `AI_PROVIDER=NONE`; deterministic analysis works without external AI credentials and reports `NOT_CONFIGURED` honestly.
- **Redis:** optional; not required for the first deployment.
- **Background workers on web:** `RUN_BACKGROUND_WORKERS=false` in the Render web service; workers run in a separate Render worker service.
- **Git:** no repository was initialised, committed or pushed. The workspace originally was not a git repo.

## 3. Test result

```powershell
& 'E:\Binance\.venv\Scripts\python.exe' -m pytest -q --tb=short
```

Result: **52 passed in 4.95s** after the root-route and environment fixes. Environment: Windows, Python 3.14 local venv, SQLite (`sqlite+aiosqlite`), Binance responses mocked with `httpx.MockTransport`. Details in `docs/TEST_REPORT.md`.

The smoke test covers: public health, Swagger docs, authenticated dashboard, signal analysis, a paper fill, and API visibility of the resulting order/position/portfolio. No exchange credentials were used and no real order was sent.

## 4. Required secrets and configuration

Set in Render dashboard only (never in `render.yaml`, GitHub, frontend JS or chat):

- `SANTO_SERVICE_TOKEN` — random 64-hex string; at least 24 chars.
- `JWT_JWKS_URL` — verifies optional Clerk identity tokens. Leave `JWT_PUBLIC_KEY` empty because it takes precedence; set `JWT_ISSUER` to the Clerk Frontend API URL and leave `JWT_AUDIENCE` empty for default Clerk session tokens.
- `EXCHANGE_CREDENTIALS_ENCRYPTION_KEY` — Fernet key for encrypting per-user Binance keys at rest.
- `DATABASE_URL` — supplied automatically by Render's PostgreSQL database.
- Optional: `AI_API_KEY`, `REDIS_URL`. Binance keys are stored per user through `/api/v1/exchange/connect` and encrypted at rest.

Production validation also requires `ALLOWED_ORIGINS` and rejects `DEV_JWT_SECRET`.

## 5. Database setup

Production start command runs migrations first:

```bash
alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 10000 --proxy-headers
```

Local development initialises tables automatically on startup; production does not. The initial migration is `b5f7ede095b5_initial_schema.py`.

## 6. Render deployment steps

1. Push this folder to a private GitHub repository.
2. Create a new Render **Blueprint** from `render.yaml`.
3. Set the secret environment variables listed above in the Render dashboard for **both** web and worker services.
4. Confirm `TRADING_MODE=PAPER`, `LIVE_TRADING_ENABLED=false`, `FUTURES_ENABLED=false`, `AUTOMATIC_TRADING_ENABLED=false`.
5. Deploy. Render creates PostgreSQL, runs `alembic upgrade head`, then starts web and worker.
6. Verify `GET /health`, `/docs`, then call an authenticated read endpoint (for example `/api/v1/dashboard/overview`).
7. Exercise a paper order. Do not enable live/futures until a separate, explicit authorisation review is completed.

## 7. Exact Base44 connection configuration

Base44 backend functions (never browser code) must call:

```text
Base URL:  <Render web service URL>
Header:    X-Santo-Service-Token: <SANTO_SERVICE_TOKEN>
Header:    X-Santo-User-Assertion: <HS256 JWT signed with SANTO_SERVICE_TOKEN>
Optional:  Authorization: Bearer <Clerk identity token>  (verified via JWT_JWKS_URL + JWT_ISSUER; JWT_PUBLIC_KEY stays empty)
```

Assertion claims:

```json
{
  "sub": "<stable-base44-user-id>",
  "role": "USER",
  "email": "user@example.com",
  "aud": "santo-backend",
  "exp": "<unix time now + 300>"
}
```

Use `OPERATOR` or `ADMIN` role only from trusted backend code for risk/settings changes, bot controls and exchange connection. Full example and endpoint map: `docs/BASE44_INTEGRATION.md`.

## 8. Known limitations

- Spot protective stops are monitored locally by the backend; the code does not assume Binance Spot stop orders exist. If the web service is down, local protective monitoring depends on a running worker.
- Futures protective reduce-only orders are implemented but disabled by the safety gates.
- The initial migration was generated against SQLite; verify it against Render PostgreSQL during the first blueprint deploy before enabling any non-paper activity.
- No performance, balance, price or trade data is fabricated; `/health` reports real database connectivity and the configured trading mode.

## 9. Second audit fixes

A second review pass found and corrected these issues before the final commit:

- RBAC used `max()` over accepted role levels, incorrectly denying `OPERATOR` on endpoints allowing `OPERATOR` or `ADMIN`. Now uses the lowest accepted level; added OPERATOR/USER tests.
- Expired worker-lease recovery deleted the old row without inserting a replacement, so the claim was not durable. The expired row is now updated in place; added ownership/expiry assertions.
- Non-paper `LIMIT` orders opened a local position before a confirmed fill. Positions and protective orders are now created only on confirmed fills; resting orders remain `SUBMITTED` with `position_id=null`.
- Rejected and `UNKNOWN` order outcomes were rolled back when the API returned an error. These terminal states are now committed before raising, with idempotency records preserved.
- A caller-requested quantity smaller than the risk-approved budget was ignored. The requested size is now used after precision/notional revalidation.
- Cancel endpoint now refuses `UNKNOWN` orders until they are reconciled with the exchange.
- Rate-limiter buckets are pruned to bound memory, and equity lookups close their owned HTTP client.

All fixes are covered by the 52-test suite and a fresh runtime scan (`docs/RUNTIME_SCAN.md`).

## 10. Deployment feedback fixes

- Added a public `GET /` response with only `/docs` and `/health` links, so the service root no longer returns a FastAPI 404.
- Hardened `.gitignore` with `.env.*` and `!.env.example` so local variants such as `.env.local` cannot be committed accidentally.
- Removed concrete Render hostnames from tracked files; deployment docs use `<Render web service URL>` placeholders.
- Confirmed service-token verification already uses `hmac.compare_digest` in `app/core/security.py` and reads `SANTO_SERVICE_TOKEN` from configuration, not source code. User-scoped endpoints still require the signed `X-Santo-User-Assertion`; a service token alone cannot identify an individual Base44 user.
