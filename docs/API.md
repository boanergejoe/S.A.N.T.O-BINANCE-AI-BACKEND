# API reference

Swagger UI: `/docs` · OpenAPI: `/openapi.json` · ReDoc: `/redoc`

## Conventions

- All protected endpoints require `X-Santo-Service-Token` plus `X-Santo-User-Assertion` (or a verified bearer identity token when configured).
- Success envelope: `{"status":"success","data":...}`; list endpoints include `meta`/paginated `data`.
- Errors: `{"status":"error","error":{"code":"...","message":"...","details":{...}}}`.
- Money values are returned as decimal strings. `simulated: true` means paper/simulated data, never a live Binance execution.
- Signals are candidates; `risk_status` becomes approved only after the risk engine validates a specific execution.

## Endpoints

### System

- `GET /health` → service/database/safety-gate status (public).

### Bot

- `GET /api/v1/bot/status` — persisted state machine status and heartbeat.
- `POST /api/v1/bot/start|pause|stop` — state transitions (OPERATOR/ADMIN).
- `POST /api/v1/bot/emergency-stop` — persistent entry shutdown, preserves protective exits.
- `POST /api/v1/bot/reset-emergency-stop` — body `{"authorization":"..."}` (minimum 6 chars).

### Dashboard / Portfolio

- `GET /api/v1/dashboard/overview` — Base44 dashboard fields including simulated flag.
- `GET /api/v1/dashboard/performance`
- `GET /api/v1/portfolio`, `GET /api/v1/portfolio/balances`

### Market

- `GET /api/v1/market/prices?symbols=BTCUSDT,ETHUSDT&market_type=SPOT`
- `GET /api/v1/market/candles?symbol=BTCUSDT&interval=1h&limit=200`
- `GET /api/v1/market/analysis?symbol=BTCUSDT&interval=1h`
- `GET /api/v1/market/scanner?market_type=SPOT&interval=1h`

### Signals

- `GET /api/v1/signals?symbol=BTCUSDT&page=1&page_size=50`
- `GET /api/v1/signals/{signal_id}`
- `POST /api/v1/signals/analyse` body `{"symbol":"BTCUSDT","market_type":"SPOT","interval":"1h"}`

### Orders / Positions

- `GET /api/v1/orders`, `POST /api/v1/orders`, `GET /api/v1/orders/{id}`, `POST /api/v1/orders/{id}/cancel`
- `GET /api/v1/positions`, `GET /api/v1/positions/{id}`, `POST /api/v1/positions/{id}/close`
  (`price` is only used for simulated paper positions; real positions close at the Binance fill price)

Order body: `symbol`, `market_type`, `side`, `order_type` (MARKET|LIMIT), `quantity`, `price`, `stop_loss`, `take_profit`, optional `idempotency_key`, `signal_id`. Any `user_id` field is ignored by design.

### History / Risk / Settings / Exchange / Notifications / Reports

- `GET /api/v1/trades/history`, `/trades/performance`
- `GET /api/v1/risk/report`, `/risk/settings`, `PUT /risk/settings`
- `GET /api/v1/settings`, `PUT /api/v1/settings`
- `GET /api/v1/exchange/status`, `POST /api/v1/exchange/connect`, `POST /api/v1/exchange/verify`, `DELETE /api/v1/exchange/disconnect`
- `GET /api/v1/notifications`, `POST /notifications/{id}/read`
- `GET /api/v1/reports/summary`, `/reports/strategy-performance`

## Status codes

`200` success · `201` order created · `401` unauthenticated · `403` forbidden/risk rejected · `404` not found · `409` conflict/emergency stop · `422` validation · `429` rate limited · `502` exchange error · `503` not configured/data unavailable.
