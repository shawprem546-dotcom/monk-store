# Changelog

## 2.0.0 — Professional release

- Fixed root package discovery and clean development installation.
- Froze the original migration and added a separate professional-schema revision.
- Added balance/referral ledgers, order history, verified reviews, threaded tickets, coupon policies/redemptions, payment events, delivery attempts, inventory fingerprints, and queued broadcasts.
- Added Redis-backed distributed rate limiting and database/Redis readiness checks.
- Added production fail-fast configuration, payment feature flags, Railway `PORT`, and pinned runtime dependencies.
- Added first-run localization, configurable banner/branding, richer home/profile/reward/policy screens, pagination, discovery, reviews, threaded support, stock-safe cart controls, buy-now, cancellation, and order timelines.
- Hardened USDT Transfer-log parsing, Litecoin quote metadata, transaction ownership, coupon concurrency, inventory reservations, delivery idempotency, referral reversal, and manual-provider restrictions.
- Added inline admin creation workflows, richer analytics, audited sensitive actions, encrypted deduplicated imports, controlled delivery retry/refund recording, and worker-based media broadcasts.
- Expanded automated tests substantially and added release/security/verification documentation.
