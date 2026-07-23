# MONK STORE Railway deployment guide

## 1. Prepare Telegram and GitHub

1. Create a bot with BotFather and keep its token private.
2. Obtain the numeric Telegram IDs for every administrator.
3. Create a private GitHub repository and place the contents of this ZIP at the repository root (`app`, `alembic`, `Dockerfile`, and `railway.json` must not sit inside another folder).
4. Commit and push the project. Never commit a real `.env` file.

## 2. Create Railway infrastructure

1. Create a Railway project.
2. Add PostgreSQL and Redis services.
3. Add a Bot service from the GitHub repository.
4. Reference PostgreSQL `DATABASE_URL` and Redis `REDIS_URL` in the Bot service.
5. Copy all applicable keys from `.env.example`; set `BOT_MODE=production`, the real `BOT_TOKEN`, `ADMIN_IDS`, and a newly generated Fernet `ENCRYPTION_KEY`.
6. Configure enabled payment methods with public receiving addresses and trusted RPC/provider endpoints. Never enter a private key or seed phrase.

The Bot start command is:

```text
sh -c 'alembic upgrade head && python -m app.bot.main'
```

Set the health path to `/health`. Railway supplies `PORT`; the bot binds it automatically.

## 3. Add the worker

Create another service from the same repository and share the same variables. Override its start command:

```text
python -m app.worker.main
```

Deploy the Bot first and confirm migration success, then deploy the Worker. Never run a second bot polling process.

## 4. First launch

1. Check Bot logs for a successful migration and polling startup; check Worker logs for clean loop startup.
2. Send `/start` from an admin account, choose a language, then open `/admin`.
3. Add a category and product; upload a product image and one disposable inventory item.
4. Upload the files in `app/assets/` to Telegram and save their file IDs with `/setting KEY | VALUE`. Supported keys include `welcome_banner_file_id`, `store_banner_file_id`, `payment_banner_file_id`, `order_completed_banner_file_id`, `admin_dashboard_banner_file_id`, and `product_placeholder_file_id`.
5. Configure terms, refund, privacy, support, store name, tagline, announcement, and order-expiry settings.
6. From a separate non-admin account, test browsing, cart, checkout, order ownership, and support.
7. Make one small real payment on the exact configured network. Confirm the worker records confirmations and delivers exactly once. Do not fabricate a transaction hash or manually approve an automatic provider.
8. Confirm backups, low-stock alerts, and support notifications, then turn maintenance mode off.

## 5. Backups and operations

- Enable Railway PostgreSQL backups or scheduled `pg_dump`, and test a restore.
- Store the Fernet key in a secret manager and separate backup; losing it makes encrypted inventory unrecoverable.
- Monitor provider timeouts, chain confirmations, low stock, delivery failures, and manual-review orders.
- Update the operator-controlled Litecoin conversion rate before accepting LTC, or replace that quote boundary with an authenticated pricing provider.
- Review applicable digital-goods, privacy, tax, sanctions, refund, and cryptocurrency rules before launch.

## Troubleshooting

- Production configuration error: set each named variable or disable the unused payment method.
- Health `503`: verify PostgreSQL and Redis variable references and service networking.
- Buttons/FSM stop responding: verify Redis connectivity.
- Payment remains pending: inspect destination, contract/network, exact amount, confirmations, expiry, and provider availability.
- Delivery does not run: inspect inventory, order/payment status, delivery attempts, worker logs, and the Fernet key.

