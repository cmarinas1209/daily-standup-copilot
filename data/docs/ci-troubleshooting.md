# CI troubleshooting

## Redis connection refused in integration tests
Symptom: `ConnectionError: Error 111 connecting to localhost:6379`. The CI runner has no Redis by default.
Fix: add a `redis:7` service container to `.github/workflows/ci.yml` under `services:` with port 6379,
and set `REDIS_URL=redis://localhost:6379/0` in the job env. Locally, tests pass because you run Redis via docker compose.

## Flaky tests
Re-run once. If it fails twice, open a ticket labelled `ci` and quarantine the test with `@pytest.mark.flaky`.

## Secrets in CI
Never paste API keys into logs, tickets or PR comments. Use repository secrets; rotate anything that leaked.
