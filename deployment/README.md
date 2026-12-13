# Deploy the TCP server

This standalone Compose file runs the C server on public TCP port 5051 with a
persistent SQLite volume. For the classroom LAN run `.\scripts\start-lan.ps1` from the repository root. The following instructions apply only to the standalone server. Use a direct TCP address for the host.
This deployment uses the application's raw TCP protocol without TLS.

## Build locally

Run from the `online-testing-app` repository root with Docker in Linux-container
mode. The example targets the x86-64 Ubuntu server. Use a new tag for each release
and keep the previous image available for rollback.

```sh
docker build --platform linux/amd64 -f deployment/Dockerfile -t online-testing-app:release-001 .
docker save -o online-testing-app-release-001.tar online-testing-app:release-001
```

The final image contains the compiled C binary, schema, runtime libraries,
Python health probe, and explicit demo data generator and question bank. Python
supports the generator and probe. Runtime code is built into the image.

## Upload and initialize

Install Docker Engine and the Docker Compose plugin on the Ubuntu server.
Upload `deployment/compose.yml`, `deployment/.env.example`, and the image archive
through SFTP to `/opt/online-testing-app`. Point the domain's A record at the
server's public IPv4 address; remove a stale AAAA record unless IPv6 reaches the
same server. Allow inbound TCP 5051 in the cloud and host firewalls while
preserving SSH access.

Run on the server:

```sh
cd /opt/online-testing-app
cp .env.example .env
chmod 600 .env
# Edit .env: exact uploaded image tag and no other variables.
docker load -i online-testing-app-release-001.tar
read -rs -p "Initial demo password: " APP_DEMO_PASSWORD
export APP_DEMO_PASSWORD
docker compose --env-file .env -f compose.yml config --quiet
docker compose --env-file .env -f compose.yml run --rm --no-deps -e APP_DEMO_PASSWORD server python3 tools/generate_demo_data.py --password-env APP_DEMO_PASSWORD --fixtures-only --questions 90
unset APP_DEMO_PASSWORD
docker compose --env-file .env -f compose.yml up -d
docker compose --env-file .env -f compose.yml ps
docker compose --env-file .env -f compose.yml logs --tail=100
```

Run the data generator before starting the public server. Compose `run` does not
publish the service's port unless `--service-ports` is added. The C server creates
the schema and does not create business fixtures. The generator creates demo
records using seed `20226031`, 90 questions, 12 students, and two teachers by
default. It reads the database path from `APP_DATA_DIR` and passwords from
`APP_DEMO_PASSWORD` with the command above. The C server does not consume this
password variable. `--fixtures-only` is available for minimal test fixtures;
the VPS uses this option to omit synthetic test history.

The .env file selects the image tag. Pass APP_DEMO_PASSWORD only to the one-off generator. The running service uses the stored SQLite password hashes. Changing an environment variable cannot rotate existing accounts.

Connect the Tk client to `anhdung0401.id.vn` on port `5051`. Verify login, question
management, an exam, and live updates through the actual desktop client. The
container healthcheck sends the C protocol's PING request and checks its reply.

## Updates and data safety

Build and upload the next tagged image locally, load it on the server, change
`APP_IMAGE` in `.env`, and run `up -d` again. Existing database records stay in the
named volume. Do not rerun the generator as part of normal application updates.
To roll back, select the previous loaded image tag and run `up -d` again; verify
database schema compatibility before rolling back across schema changes.

Keep the same Compose project name and volume name. `docker compose down`
retains data. **Do not use `down -v`, `docker volume prune`, or delete the database
volume** when records must be kept. Maintain a separate off-server database
backup. On a 10 GB disk, remove a transferred image archive after verifying
`docker load` and remove unused images deliberately.

To intentionally regenerate demo data, stop the server and request the
generator's backup-and-reset operation before restarting:

```sh
read -rs -p "Initial demo password: " APP_DEMO_PASSWORD
export APP_DEMO_PASSWORD
docker compose --env-file .env -f compose.yml stop server
docker compose --env-file .env -f compose.yml run --rm --no-deps -e APP_DEMO_PASSWORD server python3 tools/generate_demo_data.py --password-env APP_DEMO_PASSWORD --fixtures-only --questions 90 --reset
unset APP_DEMO_PASSWORD
docker compose --env-file .env -f compose.yml up -d
```

Retain the generated backup and copy it off the server separately. The service
has a 192 MB memory limit, 128-process limit, a read-only root filesystem, and a
16 MB temporary filesystem. The database volume stays writable by UID 10001.
This 512 MB server is intended for a small demonstration; monitor RAM and disk
usage, especially during concurrent password hashing.
