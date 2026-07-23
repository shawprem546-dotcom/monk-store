# MONK STORE Professional

MONK STORE is a production-oriented Telegram marketplace for automatically selling encrypted digital accounts, license keys, and Telegram-hosted files. It uses Python 3.12, aiogram 3, async SQLAlchemy, PostgreSQL, Redis, Alembic, a polling bot process, and a separate worker process.

The supplied black/neon-green reference is translated into Telegram-native banner messages, premium HTML captions, concise status copy, and inline keyboard navigation. This repository does not contain a website or mobile application.

## Architecture

- `app.bot.main`: polling bot, Redis FSM, Redis rate limits, access middleware, and `/health` readiness server.
- `app.bot.handlers.customer`: onboarding, catalog, wishlist, cart, checkout, payments, orders, reviews, rewards, policies, and threaded support.
- `app.bot.handlers.admin`: protected dashboard, management workflows, auditing, inventory import, broadcasts, refunds, and delivery retry.
- `app.services`: transactional store, payments, crypto parsing, delivery attempts, referrals, reviews, support, and inventory encryption/deduplication.
- `app.worker.main`: reservation expiry, payment polling, delivery, low-stock notifications, and batched broadcasts.
- PostgreSQL stores durable commerce data. Redis stores FSM and distributed rate-limit keys.

## What is implemented

- English, Hindi, Bahasa Indonesia, and Chinese primary navigation with persistent preference.
- Referral deep links, first-run language selection, blocked-user and maintenance enforcement.
- Configurable store name, tagline, welcome content/banner, announcement, support URL, and policies.
- Paginated categories, products, orders, new arrivals, trending, best sellers, related products, real stock, sales counts, and ratings.
- Persistent wishlist; stock-aware cart add/increase/decrease/remove/clear; buy-now and duplicate-checkout protection.
- Coupon expiry, global/per-user limits, minimum order, maximum discount, and optional category/product scope.
- PostgreSQL row-locked inventory reservation and expiry release.
- USDT BEP20 receipt, transfer-topic, contract, destination, decimals, chain ID, amount, success, and confirmation validation.
- Litecoin destination, locked amount, API-token, and confirmation validation; locked quote event and expiry metadata.
- Clearly manual Binance ID approval, limited server-side to that provider.
- Payment event history, duplicate transaction ownership protection, order history/timeline, and reward-balance checkout.
- Fernet-encrypted text delivery, Telegram document delivery, persistent per-inventory delivery attempts, controlled retry, and no secret logging.
- Verified-buyer reviews and moderation, threaded support tickets, immutable balance/referral ledgers, idempotent reward/reversal logic.
- Inline admin dashboard, emergency commands, audited balance/settings/payment/refund/review/block actions, low-stock alerts, and worker-based media broadcasts.

## Requirements

- Python 3.12
- Docker Desktop for the easiest local setup
- A Telegram bot token from BotFather
- For real payments: public receiving addresses and trusted provider/RPC credentials

Never provide private keys or wallet seed phrases to this application.

## Telegram setup

1. Open [BotFather](https://t.me/BotFather), run `/newbot`, and copy the token.
2. Obtain your numeric Telegram ID from a trusted ID bot or Telegram API update inspection. Put it in `ADMIN_IDS`; multiple IDs are comma-separated.
3. Optionally configure BotFather commands: `start`, `help`, `orders`, `support`, `language`, `terms`, `refund`, `cancel`, and `admin`.

## Local Windows setup without Docker

Start PostgreSQL and Redis locally, then in PowerShell:

```powershell
Copy-Item .env.example .env
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Put the generated key and development credentials in `.env`. For host-installed services use `localhost`, not the Compose hostnames in the example. Then:

```powershell
alembic upgrade head
python -m app.bot.main
```

In a second activated PowerShell window:

```powershell
python -m app.worker.main
```

Set `BOT_MODE=test` locally. `BOT_MODE=production` deliberately fails fast when core secrets or enabled payment configuration are absent.

## Local Docker setup

1. Copy `.env.example` to `.env` and configure the token, admin IDs, Fernet key, and payment variables.
2. Run:

```bash
docker compose config
docker compose up --build
```

Compose is only for local development. Railway production does not use it.

## Railway deployment

1. Push this project to a private GitHub repository.
2. Create a Railway project and add one PostgreSQL service and one Redis service.
3. Create the **bot service** from the repository. Share/reference `DATABASE_URL` and `REDIS_URL` from those services and add the remaining `.env.example` variables.
4. Set `BOT_MODE=production`. Railway supplies `PORT`; the app accepts it automatically and binds `0.0.0.0`.
5. The bot service command from `railway.json` is:

   ```text
   sh -c 'alembic upgrade head && python -m app.bot.main'
   ```

6. Create a second **worker service** from the same repository and variables. Override its command with:

   ```text
   python -m app.worker.main
   ```

   Only the bot runs migrations, avoiding bot/worker migration races.
7. Configure the bot health path as `/health`. It reports readiness only when PostgreSQL and Redis respond.
8. Deploy the bot first. After its migration succeeds, deploy the worker.

Polling is the default. No domain or Telegram webhook is required.

## Important variables

See the commented `.env.example`. Railway accepts generated `postgres://` and `postgresql://` URLs; they are normalized safely to `postgresql+asyncpg://` without changing an already-async URL.

- `BOT_TOKEN`, `ADMIN_IDS`, `DATABASE_URL`, `REDIS_URL`, `ENCRYPTION_KEY`
- `STORE_NAME`, `STORE_TAGLINE`, `SUPPORT_URL`, `BOT_MODE`
- `USDT_ENABLED`, `BSC_RPC_URL`, `BSC_CHAIN_ID`, `BSC_WALLET_ADDRESS`, `USDT_CONTRACT_ADDRESS`, `USDT_DECIMALS`, `BSC_CONFIRMATIONS`
- `LTC_ENABLED`, `LTC_ADDRESS`, `LTC_API_URL`, `LTC_API_TOKEN`, `LTC_CONFIRMATIONS`, `LTC_USD_RATE`, `QUOTE_EXPIRY_MINUTES`
- `BINANCE_ENABLED`, `BINANCE_ID`
- `PAYMENT_POLL_SECONDS`, `RESERVATION_MINUTES`, `REFERRAL_REWARD_PERCENT`

`LTC_USD_RATE` is an operator-controlled fallback. Update it before accepting Litecoin, or replace the quote boundary with a trusted authenticated market-data provider.

## Initial store setup

1. As an ID in `ADMIN_IDS`, send `/start`, then `/admin` or use the Admin button.
2. Use the inline `＋ Category` and `＋ Product` workflows, or emergency commands documented by `/adminhelp`.
3. Reply to a product photo with `/product_image PRODUCT_ID`.
4. Import secrets with `/inventory_add PRODUCT_ID | secret`, reply to a UTF-8 file with `/inventory_file PRODUCT_ID`, or reply to a sold digital document with `/inventory_document PRODUCT_ID`.
5. Imports are encrypted and HMAC-deduplicated. The response reports accepted, duplicate, and invalid counts.
6. Configure policies and branding with `/setting KEY | VALUE`. Supported keys and types are validated.

### Branded Telegram assets

The production artwork is in `app/assets/`: a square logo plus welcome, store, payment, order-completed, admin-dashboard, and product-placeholder banners. Upload an asset to Telegram once, copy its reusable file ID, and save it without editing source code. Banner setting keys are `welcome_banner_file_id`, `store_banner_file_id`, `payment_banner_file_id`, `order_completed_banner_file_id`, `admin_dashboard_banner_file_id`, and `product_placeholder_file_id`.

## Safe payment test

1. Keep production payment methods disabled until their addresses and providers are configured.
2. Create a low-price product and one disposable inventory item.
3. Use a separate non-admin Telegram account to place an order.
4. Send a small transaction on the exact displayed network. Never test by submitting a fabricated transaction ID and manually marking an automatic provider paid.
5. Confirm the worker records confirmations, delivers once, and creates payment, delivery, order-history, and reward-ledger records.
6. Binance references can only be approved manually and are not described as trustless verification.

## Migrations

```bash
alembic heads
alembic history
alembic upgrade head
alembic check
```

`0001` is frozen to the original table set. `0002` adds professional ledgers, reviews, ticket threads, coupon policy/redemption records, payment/delivery events, inventory fingerprints, and broadcasts. Back up PostgreSQL before any production migration.

## Verification

```bash
python -m compileall -q app alembic tests
ruff check .
mypy app tests
pytest -q
alembic heads
alembic history
alembic upgrade head
alembic check
docker build .
docker compose config
```

See `VERIFICATION.md` for commands actually run for this release and explicit unavailable-tool notes.

## Backup and recovery

- Use Railway PostgreSQL backups or scheduled `pg_dump`; test restore procedures separately.
- Back up `ENCRYPTION_KEY` in a secure password manager or secret vault. Database backups are not useful for undelivered encrypted inventory without this key.
- Keep the source repository private and never commit `.env`.
- Losing the Fernet key makes existing text inventory unrecoverable. Replacing it directly is not key rotation.

## Troubleshooting

- `ModuleNotFoundError: app`: install from the repository root with `python -m pip install -e ".[dev]"`.
- Railway database driver error: confirm `DATABASE_URL` is present; do not manually append an incompatible driver.
- Health check `503`: verify both PostgreSQL and Redis variable references and service networking.
- Bot starts but buttons stop responding: verify Redis connectivity and inspect structured logs.
- Worker does not deliver: inspect payment confirmations, order expiry, delivery attempts, inventory count, and `ENCRYPTION_KEY`.
- `BOT_MODE=production` validation error: configure every named missing variable or disable the unused payment method.
- Litecoin underpayment: verify the locked amount and the operator rate active when checkout was created.

## Security checklist

- No wallet private keys or seed phrases.
- Strong, backed-up Fernet key.
- Private source repository and least-privilege Railway access.
- Trusted BSC RPC and Litecoin provider credentials.
- Multiple tested PostgreSQL backups.
- Manual Binance approvals independently verified by an authorized admin.
- Review `SECURITY.md` before launch.
