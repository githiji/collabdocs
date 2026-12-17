FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=config.settings \
    PORT=8000

WORKDIR /app

RUN apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system collabdocs \
    && useradd --system --gid collabdocs --home-dir /app --no-create-home collabdocs

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=collabdocs:collabdocs . .

RUN mkdir -p /app/media /app/staticfiles \
    && chown -R collabdocs:collabdocs /app/media /app/staticfiles \
    && chmod +x /app/docker-entrypoint.sh

USER collabdocs

RUN python manage.py collectstatic --noinput

EXPOSE 8000

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["sh", "-c", "exec gunicorn config.wsgi:application --bind \"0.0.0.0:${PORT:-8000}\" --workers \"${GUNICORN_WORKERS:-3}\" --access-logfile - --error-logfile - --timeout 60"]
