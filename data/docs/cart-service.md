# Cart service

## Architecture
The cart service lives in `services/cart/`. `api.py` exposes REST endpoints, `store/` holds storage backends
(`memory_store.py` for tests, `redis_store.py` for production), and `middleware.py` attaches the cart to the session.

## Guest carts
Guests are identified by the `sf_guest` cookie. On login, the guest cart is merged into the user cart:
quantities are summed and duplicates collapsed by SKU.

## Frontend
`web/src/hooks/useCart.ts` is the single source of truth for cart state in the web app. Components like
`CartBadge.tsx` and `SummaryCard.tsx` subscribe to it.
