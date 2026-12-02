# Payment webhooks

## Signature verification
Webhooks are signed with HMAC-SHA256 using the signing secret from `PAYMENTS_WEBHOOK_SECRET`.
Compare signatures with a constant-time comparison. Reject requests whose timestamp is older than 5 minutes (replay protection).

## Idempotency
Order creation must accept an `Idempotency-Key` header. Store keys for 24 hours and return the original response for repeats.
This prevents duplicate charges from double submits and webhook retries.

## Secrets
Signing secrets and API keys come from environment variables only. Never log them, never commit them.
