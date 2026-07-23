# Verification report

Final production verification performed on 2026-07-20 with Python 3.12.

## Executed and passed

```text
python -m compileall -q app tests alembic       PASS
ruff check .                                    PASS (48 files)
ruff format --check .                           PASS (48 files)
mypy app tests                                  PASS (44 source files)
pytest -q -p no:cacheprovider                   PASS (31 tests)
alembic heads                                   PASS (0002 head)
alembic upgrade head                            PASS (clean disposable database)
alembic current                                 PASS (0002 head)
alembic check                                   PASS (no new operations)
application bot/worker import smoke             PASS
database URL normalization smoke                PASS
railway.json/Procfile command inspection        PASS
TODO/FIXME/NotImplementedError scan              PASS (none in application/migrations)
private-key/token/Fernet-key pattern scan       PASS (no committed secret patterns)
Telegram brand banner render/visual inspection  PASS
```

The executable Alembic lifecycle used a disposable SQLite database. PostgreSQL-specific DDL is covered by `tests/test_postgres_ddl.py`; no live PostgreSQL server was available on this host.

Pytest reported two non-failing `aiohttp` `NotAppKeyWarning` messages inside the isolated health-check test fixture. Production readiness behavior passed.

## Not executable on this host

```text
docker build .
docker compose config
live PostgreSQL/Redis integration
live Telegram polling
live USDT BEP20/Litecoin provider verification
```

Docker is not installed in the execution environment. The Dockerfile, Compose manifest, Railway manifest, dependency lock, start commands, and import paths were inspected, but the image must be built once in CI, Railway, or a Docker-equipped machine. Live integrations require the operator's real credentials and public receiving addresses and are intentionally not fabricated.

## Type-checking scope

Mypy strict mode covers the application and tests. Alembic is excluded because migration operation proxies are dynamically typed. Aiogram handler modules have a narrow framework-typing override; authorization and commerce behavior are covered by the automated suite.
