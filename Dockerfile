FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN addgroup --system monk && adduser --system --ingroup monk monk
COPY pyproject.toml requirements.lock ./
RUN pip install --upgrade pip && pip install --requirement requirements.lock
COPY . .
RUN chown -R monk:monk /app
USER monk
CMD ["sh", "-c", "alembic upgrade head && python -m app.bot.main"]
