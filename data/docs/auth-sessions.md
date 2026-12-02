# Auth and sessions

## Rate limiting
The auth gateway (`services/auth/gateway.py`) applies a token-bucket limiter from `ratelimit.py`.
Other auth features must call `ratelimit.check(key, bucket)` rather than rolling their own counters.

## Token refresh
Access tokens live 15 minutes; refresh tokens 30 days. The web client (`web/src/auth/session.ts`) should refresh
60 seconds before expiry. Refresh calls count against the per-IP bucket only.
