# AquaTrace — IoT water quality monitoring

A multi-tenant React/TypeScript + FastAPI + PostgreSQL application. The actual deployment uses PostgreSQL; SQLite is used only by the isolated test suite. No firmware or sensor calculations are included. The first account starts with an empty workspace; no fake readings are seeded.

## Start on Arch Linux

Install Docker, the Compose plugin and OpenSSL. Start Docker:

```bash
sudo pacman -Syu docker docker-compose openssl
sudo systemctl enable --now docker
# Optional: add yourself to the docker group (equivalent to root access), then log out/in.
sudo usermod -aG docker "$USER"
```

Extract the ZIP, open a terminal in the `aquatrace` directory, and run:

```bash
cp .env.example .env
sed -i "s/^POSTGRES_PASSWORD=$/POSTGRES_PASSWORD=$(openssl rand -hex 32)/" .env
chmod 600 .env
docker compose --profile dev up -d --build
docker compose ps
docker compose logs -f backend
```

Open **http://localhost:8080**. Register a user and add a device. The migration runs automatically before the API starts. The optional development mail catcher at **http://localhost:8025** receives password-reset email; it does not send mail to the internet. Use real SMTP for production. Do not expose Mailpit publicly.

To restart and stop without losing data:

```bash
docker compose --profile dev restart
docker compose --profile dev down
```

Do not use `down -v` unless you intend to delete the database volume.

### Windows 11 (PowerShell)

Install Docker Desktop with WSL2 and Linux containers enabled. From the extracted `aquatrace` folder:

```powershell
Copy-Item .env.example .env
$secret = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLower()
(Get-Content .env) -replace '^POSTGRES_PASSWORD=$', "POSTGRES_PASSWORD=$secret" | Set-Content .env -Encoding ascii
docker compose --profile dev up -d --build
docker compose ps
```

The secret generation command requires PowerShell 7+. In Windows PowerShell 5.1 use:

```powershell
$bytes = New-Object byte[] 32
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($bytes)
$secret = -join ($bytes | ForEach-Object { $_.ToString('x2') })
(Get-Content .env) -replace '^POSTGRES_PASSWORD=$', "POSTGRES_PASSWORD=$secret" | Set-Content .env -Encoding ascii
```

Run the replacement only while the password line is empty. Never change an existing initialized database password merely by editing `.env`.

## Send a reading (HTTP contract only)

1. Register and sign in. Go to Devices → Add device.
2. Enter a unique identifier such as `WEMOS_001`. Copy the returned random device credential once. Store it securely in your device's existing configuration.
3. Send POST requests to `/api/v1/device/readings` with `Content-Type: application/json` and `X-Device-Key` headers. For remote devices use the deployed HTTPS hostname. `localhost` on a device is not your server.

Example terminal request (the example data is synthetic and should only be used for a test device):

```bash
read -rs -p 'Device API key: ' DEVICE_KEY; echo
curl -i http://localhost:8080/api/v1/device/readings \
  -H "X-Device-Key: $DEVICE_KEY" -H 'Content-Type: application/json' \
  -d '{"device_id":"WEMOS_001","capture_id":"test-001","temperature":28.5,"tds":420.5,"turbidity":65.2,"sample_count":10,"captured_at":"2026-11-29T10:00:00Z"}'
unset DEVICE_KEY
```

Expected: `201` with `id`, `duplicate: false`, and `received_at`. Resending the same `capture_id` for this device returns `200` and the existing ID, with `duplicate: true`. It does not modify the existing measurement. `401` means an invalid, revoked or inactive credential; `403` means the optional identifier does not match; `422` means invalid JSON fields; `429` is a rate limit. At least one sensor value is required. Missing sensor fields can be null; timestamps require an offset. TDS is nonnegative and relative turbidity is 0–100. Sensor values are accepted as provided rather than recalculated. Additional finite numeric sensor fields can be stored under `extra` (up to 32 keys). The standard graphs are for the three named sensors. Keep capture IDs stable across retries; do not reuse IDs for distinct measurements.

For PowerShell use `Invoke-RestMethod -Method Post -Uri 'http://localhost:8080/api/v1/device/readings' -Headers @{'X-Device-Key'=$key} -ContentType 'application/json' -Body ($payload | ConvertTo-Json)` after setting `$key` securely and `$payload` to the fields above.

## Application usage and design decisions

- Registration, opaque server-side sessions, Argon2id password hashes, password change, reset email, logout, profile and database-stored preferences.
- The first successful new device upload creates a measurement record. Duplicate uploads refresh contact time but do not create new records. Offline status is based on the configured inactivity timeout (default 15 minutes); devices without a contact are offline, but offline alerts start after a first contact.
- Device owners may share only their own devices; the group owner or permitted admin can remove a share. Credential generation, revocation and permanent device deletion are intentionally owner-only, even if a collaborator has `devices.manage`. Collaborators with that permission may change device name, enable/disable, timeout and thresholds.
- Group owners always have full group permissions. Admins have independently assigned permissions; only owners can promote admins or edit an existing admin. Admins cannot grant permissions they do not possess or modify their own role. A member may have independent device/record permissions but administration actions require owner/admin role. Private devices remain isolated. Multiple authorized group memberships combine effective device access; group filters limit the selected records to that group's permitted devices. Group members see all historical readings of a shared device while their grant is active.
- The location belongs to the reading. Coordinates are optional and selected on OpenStreetMap; browser geolocation is explicitly requested only when its button is clicked. No reverse-geocoding service is configured. OSM tile access needs internet and is subject to its usage policy.
- Thresholds start unconfigured. Enter four calibrated increasing boundaries for five color levels; low/high alert conditions use the outermost boundaries. No universal drinking-water safety claims are made. Threshold and offline alerts are in-app only. SMTP is implemented for password reset, not alert delivery.
- Dashboard widgets, widget order, graph style, theme, default monitored device, date range, record count and alert toggles are stored per user. Sensor pages have exact statistics and time-bucket means for large ranges. Graphs across several devices combine values; select a single device for meaningful classification. Device values are immutable after capture; authorized metadata edits and deletions are audited.
- WebSocket clients receive authorization-scoped refresh signals (approximately every 3 seconds when the scoped state changes), not globally broadcast raw readings. REST rechecks current permissions before delivering records. A periodic offline sweep and minute-level fallback refresh are included. This design is simple and works with more than one API process, but is not optimized for thousands of live connections.
- CSV export checks both view and export permissions and escapes spreadsheet formula prefixes. Exports are limited to 100,000 records per request.

## API / migrations / tests

- Health: `/api/health`
- OpenAPI: `/openapi.json`; Swagger: `/docs` (Swagger assets require internet; local API direct access avoids proxy CSP restrictions, see deployment notes).
- Authenticated browser mutations require `X-AquaTrace-CSRF: 1`, a same-origin request, and a session cookie where applicable. Device ingestion is independent of user sessions.
- API routes are under `/api/v1`; see OpenAPI for request schemas. User-facing GET routes require a valid session.

Migrations:

```bash
docker compose exec backend alembic current
docker compose exec backend alembic upgrade head
```

Run isolated backend tests inside a throwaway service container (never use your production DB for tests):

```bash
docker compose run --rm --user root backend sh -c 'pip install -r requirements-dev.txt && python -m pytest -q'
```

Test with a **dedicated disposable PostgreSQL database** instead of SQLite (the tests drop/recreate every application table):

```bash
docker compose exec db sh -c 'createdb -U "$POSTGRES_USER" aquatrace_test'
docker compose run --rm --user root backend sh -c 'pip install -r requirements-dev.txt && TEST_DATABASE_URL="${DATABASE_URL%/*}/aquatrace_test" python -m pytest -q'
```

Frontend tests and build on Arch (or Node 22 on Windows):

```bash
sudo pacman -S nodejs npm
cd frontend
npm install
npm test
npm run build
```

For direct backend development on Arch, install Python and PostgreSQL (`sudo pacman -S python python-pip postgresql`), or start the Compose DB and publish it only to loopback using a local override. Create a database and a non-superuser role, and export a matching URL. From `backend/`:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
export DATABASE_URL='postgresql+psycopg://YOUR_USER:YOUR_URL_SAFE_PASSWORD@localhost:5432/aquatrace'
export APP_ORIGIN=http://localhost:5173 COOKIE_SECURE=false
alembic upgrade head
uvicorn app.main:app --reload
```

In a second terminal, `cd frontend && npm install && npm run dev`, then use `http://localhost:5173`. On Windows use `py -3 -m venv .venv`, `.\.venv\Scripts\Activate.ps1`, and PowerShell `$env:DATABASE_URL=...` syntax. The Vite dev proxy forwards API requests and WebSockets to port 8000.

## Public deployment (HTTPS-ready, not certified production-ready)

1. Set DNS for your own domain. Deploy to a server running Docker and Compose. Copy `.env.production.example` to `.env`, generate a unique URL-safe database password, set `APP_ORIGIN=https://YOUR_DOMAIN`, `COOKIE_SECURE=true`, and configure real SMTP. Keep `.env` private and do not commit it. The bundled Compose stack binds the Nginx frontend to loopback and does not publish PostgreSQL or the API.
2. Put a TLS reverse proxy on the host, e.g. Caddy using `deploy/Caddyfile.example`. Replace the example hostname, install Caddy (`sudo pacman -S caddy` on Arch), copy the edited configuration to `/etc/caddy/Caddyfile`, and enable `sudo systemctl enable --now caddy`. Only expose ports 80 and 443 (and restricted SSH); configure firewall, DNS and certificate renewal. Run `docker compose up -d --build` without the development profile.
3. Verify TLS, secure cookies, reset email delivery, WebSocket connectivity, and the external ingestion API. The supplied rate limits are intentionally conservative. Behind an outer TLS proxy the internal Nginx IP-based limits may group users behind the proxy; configure a tightly scoped trusted real-IP chain for your deployment. Do not accept untrusted forwarded headers from the public internet. Review the OpenAPI/docs exposure and restrict it if required.
4. Run the PostgreSQL integration tests, frontend build/tests, dependency audits, browser end-to-end tests and a security review before public exposure. Rotate secrets periodically; monitor logs and capacity. For higher-scale workloads replace the per-connection database polling and periodic full-device sweeps with a queue/pub-sub and targeted jobs. Add observability and abuse controls suitable for your hosting provider.

### Backup and restoration

```bash
docker compose exec -T db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > aquatrace.dump
# Restore into a NEW database after creating it, not over the running production DB.
docker compose exec db sh -c 'createdb -U "$POSTGRES_USER" aquatrace_restore'
docker compose exec -T db sh -c 'pg_restore --no-owner -U "$POSTGRES_USER" -d aquatrace_restore' < aquatrace.dump
```

Encrypt backups, store them offsite, test restores, and manage retention. On Windows run binary backup redirection from CMD or PowerShell 7.4+, not legacy PowerShell text redirection.

## ER diagram

```mermaid
erDiagram
 USERS ||--o{ AUTH_SESSIONS : owns
 USERS ||--o{ PASSWORD_RESETS : requests
 USERS ||--o{ DEVICES : owns
 USERS ||--o{ GROUPS : owns
 USERS ||--o{ GROUP_MEMBERS : joins
 GROUPS ||--o{ GROUP_MEMBERS : contains
 GROUPS ||--o{ GROUP_INVITATIONS : issues
 USERS ||--o{ GROUP_INVITATIONS : receives
 GROUPS ||--o{ GROUP_DEVICES : shares
 DEVICES ||--o{ GROUP_DEVICES : linked
 DEVICES ||--o{ SENSOR_READINGS : captures
 USERS ||--o{ SENSOR_READINGS : manually_creates
 USERS ||--o{ NOTIFICATIONS : receives
 DEVICES ||--o{ NOTIFICATIONS : triggers
 USERS ||--o{ AUDIT_LOGS : actor
 DEVICES ||--o{ AUDIT_LOGS : subject
 USERS {
 string id PK
 string email UK
 string password_hash
 json preferences
 }
 DEVICES {
 string id PK
 string owner_id FK
 string identifier UK
 string key_hash UK
 json thresholds
 datetime last_seen
 }
 GROUP_MEMBERS {
 string id PK
 string group_id FK
 string user_id FK
 string role
 json permissions
 }
 SENSOR_READINGS {
 string id PK
 string device_id FK
 string capture_id
 float temperature
 float tds
 float turbidity
 datetime captured_at
 datetime received_at
 float latitude
 float longitude
 json extra
 }
```

Profiles/preferences, key hashes, metadata, threshold configuration and per-member permission sets are co-located with their owning row where appropriate. This avoids extra joins for one-to-one data; relational ownership, memberships, shares, notifications and readings have foreign keys, indexes and uniqueness constraints. Rate buckets are a separate operational table.

## Verification performed in generation environment

- Python syntax compilation and four integration tests passed using a temporary SQLite DB. The Alembic initial migration applied successfully to a temporary SQLite DB. The tests use the real API and authorization logic, not a mocked backend.
- Docker, PostgreSQL server and psycopg were unavailable in the generation environment, so PostgreSQL, Docker Compose startup, and HTTPS were not executed here.
- npm registry DNS resolution failed (`EAI_AGAIN`), so frontend dependencies could not be downloaded, and TypeScript type checking against installed dependencies, the Vite build, frontend tests and browser rendering were not run here. Dependency ranges are compatible-target selections, not a verified latest-version lockfile. Run `npm install` and commit its generated lockfile before production.
- Remaining limitations: no reverse geocoding or optional alert emails; separate sensor export currently exports the full record columns for its filter; default dashboard preference selects one device or all accessible devices; no full browser E2E suite or independent penetration test. The application is a functional implementation candidate, not an independently verified production service.
