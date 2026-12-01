# Test report

## Run

```powershell
.\.venv\Scripts\python -m pytest -v
```

Tests use a temporary SQLite database and `httpx.MockTransport` for Binance responses. No real orders are placed.

## Coverage map

| Area | Test file |
|---|---|
| Health, authentication, RBAC, user isolation | `tests/test_authentication.py`, `tests/test_api.py` |
| Binance connectivity, market data, error codes, stale data | `tests/test_market_data.py` |
| Indicators, strategies, AI-not-configured behaviour, signal schema | `tests/test_ai_engine.py` |
| Risk rejection, daily/weekly loss, exposure, notional, hard ceiling, emergency rejection | `tests/test_risk_manager.py` |
| Decimal sizing, exposure cap, precision, wrong stop side | `tests/test_position_sizing.py` |
| Paper execution, duplicate prevention, realised P&L, protective failure | `tests/test_execution.py` |
| Emergency stop persistence, selective cancellation, explicit reset | `tests/test_emergency_stop.py` |
| Worker lease recovery | `tests/test_worker_recovery.py` |
| End-to-end smoke (health, docs, auth, dashboard, analysis, paper fill) | `tests/test_smoke_flow.py` |

## Latest run

- Date: 2026-12-01
- Command (from `E:\Binance\santo-binance-trader`):
  ```powershell
  & 'E:\Binance\.venv\Scripts\python.exe' -m pytest -q --tb=short
  ```
- Result: **46 passed in 2.62s** (clean re-run after removing generated SQLite files)
- Environment: Windows, Python 3.14 (`E:\Binance\.venv`), SQLite (`sqlite+aiosqlite`), Binance responses mocked with `httpx.MockTransport`.
- Safety gates during tests: `TRADING_MODE=PAPER`, `LIVE_TRADING_ENABLED=false`, `FUTURES_ENABLED=false`, `AUTOMATIC_TRADING_ENABLED=false`, `RUN_BACKGROUND_WORKERS=false`.
- Live trades executed: **0**.
- Exchange credentials used: **none**.
