# Security documentation

## Secrets and identity

- `SANTO_SERVICE_TOKEN` (≥24 chars, recommend 64 hex) authenticates Base44 backend functions. Stored only in environment variables of both services and Base44 backend config. Constant-time comparison is used.
- End users are identified by a signed short-lived assertion (`X-Santo-User-Assertion`) or a verified Base44 identity token (`Authorization: Bearer`). Raw user ids in bodies/queries are ignored.
- `JWT_PUBLIC_KEY` / `JWT_JWKS_URL` verify Base44 identity tokens. Set exactly one: `JWT_PUBLIC_KEY` takes precedence, so leaving it set would bypass Clerk JWKS. For Clerk session tokens use `JWT_JWKS_URL`, set `JWT_ISSUER` to the Clerk Frontend API URL, and leave `JWT_AUDIENCE` empty because those tokens have no `aud` claim. `DEV_JWT_SECRET` works only outside production and is rejected in production.
- `EXCHANGE_CREDENTIALS_ENCRYPTION_KEY` is a Fernet key used for authenticated encryption at rest. Decrypted values are never logged or returned. Losing/rotating the key makes stored credentials unreadable — reconnect them.
- AI provider key and Binance credentials stay server-side. No credential is ever included in an API response or frontend JavaScript.

## Exchange key guidance

- Use separate keys for Spot Testnet, Futures Demo and Production.
- Trading permission only. **Withdrawals must be disabled** — the backend rejects keys reporting withdrawal permission and hard-fails if `WITHDRAWALS_ENABLED=true`.
- IP-whitelist Render egress IPs where supported.
- The backend checks `canTrade` and withdrawal flags, including Binance's `canWithdraw`, during `/exchange/verify`.
- Only MARKET and LIMIT orders are enabled. Added order types require validation of protective behaviour first.

## Isolation and authorization

- Every user-owned query filters by verified `user_id`; cross-user access returns 404.
- Roles: `USER`, `TRADER`, `ANALYST`, `OPERATOR`, `ADMIN`. Administrative endpoints require `OPERATOR`/`ADMIN` from the signed assertion.
- Emergency stop persists in `bot_status` and cannot be reset without explicit authorization. It blocks entries before any market data call.

## Capital protection

- Hard ceilings are enforced in code and cannot be changed by frontend settings: 1% risk/trade, 2% daily loss, 6% weekly loss, 35% exposure, 6 open positions, 1x max leverage, withdrawals off, martingale off.
- Minimum notional and precision filters cause rejection, never an increase in risk allocation.
- Every rejected trade writes a `risk_events` row and an audit log.
- Protective-order failure immediately activates emergency stop; unprotected positions are never left silently.

## Transport and infrastructure

- HTTPS only in production (Render terminates TLS). CORS allows only `ALLOWED_ORIGINS`.
- Per-path in-memory rate limit (120 req/min default); use a shared Redis/rate-limiter for multi-instance production.
- Structured JSON logs with secret redaction; generic 500 responses.
- Idempotency keys stored in `idempotency_records`; Binance `newClientOrderId` is deterministic per key. Unknown submission status is reconciled before any retry.

## Reporting a suspected issue

Rotate `SANTO_SERVICE_TOKEN` and `EXCHANGE_CREDENTIALS_ENCRYPTION_KEY`, revoke Binance keys, activate emergency stop, and review `audit_logs` and `risk_events`. Never post secrets in issues or chat.
