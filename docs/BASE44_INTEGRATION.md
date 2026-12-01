# Base44 → S.A.N.T.O backend integration

The browser must never hold backend secrets. Base44 **backend functions** call this Python API server-to-server with the service token and a signed short-lived identity assertion for the end user.

## Authentication model

1. Base44 backend function verifies the logged-in Base44 user using Base44's own auth.
2. It signs a JWT assertion with `SANTO_SERVICE_TOKEN` (HS256):

```json
{
  "sub": "<stable-base44-user-id>",
  "role": "USER",
  "email": "user@example.com",
  "aud": "santo-backend",
  "exp": <unix-time-now-plus-300>
}
```

3. It calls the Python backend with:

```
X-Santo-Service-Token: <SANTO_SERVICE_TOKEN>
X-Santo-User-Assertion: <signed JWT>
Authorization: Bearer <Base44 identity token>   # optional second layer; verified when JWT_PUBLIC_KEY/JWKS is configured
```

Raw user ids are **never** accepted from request bodies or query strings. The backend derives `user_id` from the verified assertion or a verified identity token. A service token alone has no end-user context and cannot access user data endpoints.

Example Node/Base44 backend function:

```js
import jwt from "jsonwebtoken";

export default async function callSanto(req) {
  const user = await base44.auth.me(); // Base44 server-side verification
  const assertion = jwt.sign(
    { sub: user.id, role: "USER", email: user.email, aud: "santo-backend" },
    process.env.SANTO_SERVICE_TOKEN,
    { algorithm: "HS256", expiresIn: "5m" }
  );
  const res = await fetch(`${process.env.SANTO_BACKEND_URL}/api/v1/dashboard/overview`, {
    headers: {
      "X-Santo-Service-Token": process.env.SANTO_SERVICE_TOKEN,
      "X-Santo-User-Assertion": assertion,
      "Content-Type": "application/json",
    },
  });
  if (!res.ok) throw new Error(`Santo API ${res.status}: ${await res.text()}`);
  return (await res.json()).data;
}
```

## Response format

All successful responses: `{"status":"success","data":...,"meta":...}`. Errors: `{"status":"error","error":{"code":"...","message":"...","details":{}}}`. Pagination data: `{"items":[],"total":0,"page":1,"page_size":50}`.

## Endpoint map

| UI need | Endpoint |
|---|---|
| Health / uptime | `GET /health` (public) |
| Bot status | `GET /api/v1/bot/status` |
| Dashboard | `GET /api/v1/dashboard/overview`, `/performance` |
| Portfolio | `GET /api/v1/portfolio`, `/balances` |
| Market | `GET /api/v1/market/prices`, `/candles`, `/analysis`, `/scanner` |
| Signals | `GET /api/v1/signals`, `/{id}`, `POST /analyse` |
| Orders | `GET/POST /api/v1/orders`, `GET /{id}`, `POST /{id}/cancel` |
| Positions | `GET /api/v1/positions`, `/{id}`, `POST /{id}/close` |
| History | `GET /api/v1/trades/history`, `/performance` |
| Risk | `GET /api/v1/risk/report`, `/settings`, `PUT /settings` |
| Controls | `POST /api/v1/bot/start`, `/pause`, `/stop`, `/emergency-stop`, `/reset-emergency-stop` |
| Exchange | `GET /api/v1/exchange/status`, `POST /connect`, `/verify`, `DELETE /disconnect` |
| Settings | `GET/PUT /api/v1/settings` |
| Notifications | `GET /api/v1/notifications`, `POST /{id}/read` |
| Reports | `GET /api/v1/reports/summary`, `/strategy-performance` |

Administrative actions (`risk/settings` PUT, bot controls, exchange connect, settings PUT) require role `OPERATOR` or `ADMIN` in the signed assertion. Issue those roles only from trusted Base44 backend code.

## CORS

Set `ALLOWED_ORIGINS` to the exact Base44 app origins (comma-separated). Browser requests are not the primary path; backend functions should call the API server-to-server.
