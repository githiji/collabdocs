# CollabDocs

A lightweight collaborative document editor foundation built with Python, Django, PostgreSQL/SQLite, Django Templates, Tailwind CSS, and Quill.js.

## Project Structure

```text
collabdocs/
├── config/             # Project settings, URLs, ASGI/WSGI entrypoints
├── accounts/           # Custom user model, authentication, and user management
├── documents/          # Document creation, editing, ownership, and sharing
├── ai_assistant/       # Document-scoped AI actions and safe calculations
├── core/               # Landing page, dashboard, and shared app functionality
├── templates/
│   ├── accounts/
│   ├── documents/
│   ├── core/
│   ├── includes/
│   └── base.html
├── static/
│   ├── css/
│   ├── js/
│   └── images/
├── media/
│   └── uploads/
├── tests/
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
└── manage.py
```

## Docker development

Prerequisites: Docker Desktop (or another Docker Engine) with Docker Compose v2.

1. Create a local environment file without overwriting an existing one, then
   update the sample Django secret and PostgreSQL password:

   ```powershell
   if (!(Test-Path .env)) { Copy-Item .env.example .env }
   ```

   Keep `.env` private. The Compose configuration passes it to the web
   container at runtime; it is excluded from the build context and image.

2. Build and start the app and PostgreSQL:

   ```powershell
   docker compose up --build
   ```

   The web container waits for PostgreSQL, applies migrations, then starts
   Gunicorn on <http://localhost:8000>. Django static assets are collected
   during image build and served by WhiteNoise. Private attachments are stored
   in the `collabdocs_media` volume and are still downloaded only through the
   existing authorized application endpoints.

3. Create an administrator:

   ```powershell
   docker compose exec web python manage.py createsuperuser
   ```

4. Run tests on the host (they do not require Docker):

   ```powershell
   python -m pip install -r requirements-dev.txt
   pytest
   ```

5. Stop containers while preserving database and media volumes:

   ```powershell
   docker compose down
   ```

   `docker compose down -v` deletes the named volumes and their data; use it
   only when that data is intentionally disposable.

### Docker data backups

PostgreSQL and uploaded media use separate named volumes. Back up both before
upgrades or destructive operations. For example, export the database with:

```powershell
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > collabdocs.sql
```

Back up the `collabdocs_media` Docker volume to the current directory with:

```powershell
docker run --rm `
  --mount type=volume,source=collabdocs_media,target=/data `
  --mount "type=bind,source=$($PWD.Path),target=/backup" `
  alpine:3.21 tar -czf /backup/collabdocs-media.tar.gz -C /data .
```

Store database and media backups outside the Docker host and periodically test
restoring them.

### Running without Docker

The settings continue to support SQLite for native development. Create `.env`
as above, set `DB_ENGINE=sqlite` and `DB_HOST=localhost`, install
`requirements-dev.txt`, then run:

```powershell
python manage.py migrate
python manage.py runserver
```

## Deployment to Render

Use Render-managed PostgreSQL for durable relational data and configure the
existing `DB_ENGINE=postgresql`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`,
and `DB_PORT` variables from that database's connection details. Do not use the
Compose database container or local Docker volumes as production storage.

For deployments with multiple web instances, set `RUN_MIGRATIONS=false` on the
web service and run `python manage.py migrate --noinput` once as the deployment
pre-deploy/release command. The Compose setup runs migrations at web startup
because it starts a single web instance.

Render containers have ephemeral filesystems by default. Attach a persistent
disk mounted at `/app/media` for private attachments; the current local-file
storage expects that path to be persistent. Render disks are tied to one
service instance and do not provide shared storage for horizontally scaled
web instances. For multi-instance deployments, migrate media to a private
object-storage backend and keep downloads behind CollabDocs authorization
checks (or use short-lived authorized URLs). Configure backups for both the
Render PostgreSQL database and the media disk; do not publish the media path
as static content.

## Configuration

`.env.example` documents the current Django, PostgreSQL, OpenAI, and production
security variables. Compose uses the existing `DB_*` settings rather than
introducing a second `DATABASE_URL` parsing convention. The OpenAI key is only
passed into the web container at runtime and is never a Docker build argument.

## Document sharing

Document owners can share documents with existing registered users as Viewers or
Editors. Viewers can read documents and download attachments; Editors can also
edit content, rename documents, and manage attachments. Only owners can delete
documents or manage sharing. Share changes are enforced by the server, and
attachment files remain private behind authenticated download endpoints.

## AI document assistant

The document detail page includes an AI assistant for summarizing document text,
answering questions about the current document, extracting structured facts,
suggesting writing improvements, and calculating arithmetic expressions.
Document-reading operations are available to Owners, Editors, and Viewers.
Writing suggestions are limited to Owners and Editors and are never inserted
without an explicit user action. Calculations use a bounded Python AST parser;
they are not sent to the AI provider.

The `ai_assistant` app keeps its HTTP views thin and separates Quill text
extraction, provider integration, and deterministic calculations into
`ai_assistant/services/`. The provider receives only bounded plain-text content
from the currently authorized document. Attachment extraction and persistent
conversation history are not supported.

Configure these environment variables in `.env` or the deployment environment:

| Variable | Purpose | Default |
| --- | --- | --- |
| `OPENAI_API_KEY` | Server-side OpenAI API credential; leave unset to disable provider-backed actions | unset |
| `OPENAI_MODEL` | OpenAI Responses API model | `gpt-4o-mini` |
| `OPENAI_TIMEOUT_SECONDS` | Provider request timeout | `20` |
| `AI_MAX_DOCUMENT_CHARS` | Maximum document text included in a provider request | `12000` |
| `AI_MAX_REQUEST_BYTES` | Maximum JSON body size accepted by assistant endpoints | `8192` |
| `AI_MAX_REQUESTS_PER_MINUTE` | Per-user, per-document request limit | `20` |

Set `OPENAI_API_KEY` only on the server. It is not included in rendered HTML or
client-side code. With no key, provider-backed actions return a clear
configuration error; calculator operations continue to work. The app does not
make provider requests during tests; tests replace the OpenAI client with a
mock.

Run the complete suite with `pytest`. The usage throttle uses Django's configured
cache, so multi-worker deployments should configure a shared cache backend for
a global rate limit.

Known limitations: only Quill Delta text inserts are sent for analysis (embeds
and attachments are ignored); extraction accuracy depends on the configured
model; and assistant prompts/responses are not persisted.
