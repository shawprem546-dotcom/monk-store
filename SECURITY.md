# Security and threat boundaries

## Application guarantees

- Financial values use `Decimal`/PostgreSQL `Numeric`; floats are not used for money.
- Inventory text is encrypted with Fernet before storage. HMAC fingerprints support deduplication without storing plaintext fingerprints.
- Payment transaction ownership and delivery attempts have database uniqueness constraints.
- Automatic providers are confirmed from provider/RPC data, not from user-submitted transaction IDs alone.
- Admin handlers use server-side `ADMIN_IDS` middleware. Sensitive adjustments and state changes are audited.
- Redis-backed throttles work across multiple bot instances.
- Structured logs intentionally exclude decrypted inventory, keys, tokens, and private messages.

## Operator responsibilities

- Keep `BOT_TOKEN`, `ENCRYPTION_KEY`, provider tokens, Railway access, and database backups secret.
- Never add wallet private keys or seed phrases. This application needs public receiving addresses only.
- Use trusted BSC/Litecoin providers and monitor provider behavior, chain reorganizations, rate limits, and outages.
- Keep `LTC_USD_RATE` current or replace the quote provider boundary. A stale fallback rate is a business risk.
- Independently verify Binance ID references. They are manual payments, not trustless chain validation.
- Review local consumer, tax, sanctions, privacy, cryptocurrency, and digital-goods laws. Configurable policy text is not legal advice.
- Restrict database access. Anyone with both the database and Fernet key can decrypt undelivered text inventory.
- Back up the Fernet key separately. Losing it makes encrypted inventory unrecoverable.

## Delivery ambiguity

Telegram has no merchant idempotency key for `sendMessage`/`sendDocument`. MONK STORE commits a `sending` delivery attempt before calling Telegram. A process crash after Telegram accepts a message but before success is recorded leaves an intentionally ambiguous attempt and blocks automatic resend. An admin must review it; this prevents blind duplicate disclosure at the cost of possible manual recovery.

## Reporting

Do not include secrets, decrypted inventory, full private ticket content, or customer credentials in a vulnerability report. Rotate exposed bot/provider credentials immediately and assess database/Fernet-key exposure separately.
