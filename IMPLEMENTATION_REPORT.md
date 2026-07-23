# MONK STORE implementation report

## Delivered system

MONK STORE is an aiogram 3 long-polling Telegram commerce bot with a separate worker, PostgreSQL as the authoritative store, Redis-backed FSM/rate limiting, async SQLAlchemy transactions, Alembic migrations, encrypted inventory, and Railway-ready service commands.

## Customer experience

- First-run language selection, one-time referral attribution, maintenance/block enforcement, and returning-user home flow.
- Paginated categories, products, search, best sellers, new arrivals, related products, wishlist, live stock, ratings, and product media.
- Stock-aware cart, quantity changes, coupon and reward application, locked checkout totals, payment selection, order history, and ownership checks.
- USDT BEP20 and Litecoin transaction submission and chain-bound validation; optional manual Binance reference flow.
- Encrypted text/document fulfillment, reviews restricted to delivered purchases, rewards/referrals, policy screens, and threaded support.

## Administration and operations

- Server-side `ADMIN_IDS` enforcement on commands, callbacks, and router middleware.
- Dashboard plus category, product, inventory, coupon, order, user, review, ticket, setting, broadcast, and analytics operations.
- Bulk inventory import with validation, encryption, masking, and HMAC duplicate detection.
- Audited adjustments and state changes, low-stock notifications, reservation cleanup, payment polling, delivery retry controls, and broadcast batching.

## Payment and fulfillment safety

- Money uses `Decimal`/`Numeric`; checkout recalculates authoritative prices under transaction locks.
- Inventory is row-locked and reserved before an order is exposed for payment.
- Transaction hashes, payment events, coupon redemptions, reward ledger entries, referral rewards, and delivery attempts have database-backed uniqueness/idempotency controls.
- Automatic delivery occurs only after provider validation and required confirmations. The code stores no private keys.
- Ambiguous Telegram sends remain blocked for manual review instead of risking duplicate credential disclosure.

## Approved brand implementation

`app/assets/` contains a square geometric MONK logo plus welcome, store, payment, completed-order, admin, and product-fallback banners in the approved deep-black, charcoal, white, muted-gray, and neon-lime direction. The artwork contains no person or mascot. Upload banners to Telegram, then store returned file IDs with `/setting`; every banner key is changeable without a source edit.

## Process topology

- Bot: `alembic upgrade head && python -m app.bot.main`
- Worker: `python -m app.worker.main`
- Readiness: `GET /health` on Railway `PORT`

Only the bot service runs migrations. The worker never starts Telegram polling.

