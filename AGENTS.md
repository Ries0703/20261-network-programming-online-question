# Working on Online Testing

Start with [README.md](README.md) for the Windows setup, file map and diagrams. Run commands from the directory containing this file. This project has its own Git repository, even when checked out inside a coursework folder.

## Choose the right environment

- **Development and tests** use Docker Desktop in Linux container mode. Start the dev container with `docker compose up -d --build dev`. Run `docker compose exec -T dev make test`. The suite builds C with warnings as errors, runs Tk under Xvfb and starts isolated servers on temporary ports.
- **Windows GUI** requires Python 3 with Tcl/Tk when running from source. Run `.\scripts\open-demo.ps1 -CheckOnly` to verify Python. For native UI checks, first build the dev image and run `docker compose exec -T dev make all`, then `python tools/check_windows_ui.py` from an interactive Windows desktop. The test opens real windows and writes screenshots to `build/windows-ui/`.
- **Default deployment** uses anhdung0401.id.vn on TCP 5051. Use disposable local servers for tests. The editable deployment diagram lives in presentation/deployment.drawio.
- **Classroom LAN fallback** uses `.\scripts\start-lan.ps1` on one computer. It builds the C binary, seeds an empty database and recreates the server on port 5051. Recreating it disconnects clients. Use the test environment for development. The LAN volume and development volume are separate. Keep the generated password file, databases and binaries out of Git.
- **Client only** can use the standalone Windows EXE on the same LAN. For source builds run `.\scripts\build-client.ps1` with PowerShell 7 and x64 Python with Tk. Only the LAN fallback requires the current LAN address.

## Follow an operation across the application

1. Start at the relevant screen in `client/features/`. For example, follow `save_answer` in [attempts.py](client/features/attempts.py) into [controller.py](client/shared/controller.py) and [network.py](client/shared/network.py).
2. Find the command in [access.c](server/shared/access.c) and the client permission mirror in [boundaries.py](client/shared/boundaries.py). The server independently checks role and resource scope. Verify both allowed and rejected requests.
3. Read [main.c](server/main.c) for framing, session checks, transactions and event delivery. Feature handlers in `server/features/` return NULL to pass an unrelated command to the next handler. An error is a handled response.
4. Check [app-schema.sql](server/app-schema.sql) for persisted constraints. Existing LAN databases survive restarts. CREATE TABLE IF NOT EXISTS does not migrate existing columns.
5. For a new command update the handler, admission policy, GUI caller, tests and any affected protocol slides. Keep stable wire error names in [errors.c](server/shared/errors.c).

## Rules that matter during changes

- Use one compact UTF-8 JSON object per LF-delimited TCP frame. A request ID belongs to one client. An event may arrive between responses. Never update Tk widgets from a socket worker.
- Keep the business transaction inside the server lock and blocking socket writes outside it. Timer expiry commits independently of the following command. A failed late save must not undo timeout scoring.
- When a save response is missing, reload the persisted state. Replaying a mutation can create duplicate work. Preserve the difference between an absent answers field and an explicitly empty object on submission.
- Check room eligibility again at start. Draw one common room paper, then store independent attempts. Resuming an attempt reads the snapshot. Student score and feedback visibility must also hold for history and statistics.
- Keep credentials, answer keys and raw request bodies out of traces. Use a client trace number under Admin → Activity log → Request traces.

## Focused verification

Run a single file inside the dev container before the full suite if useful.

```powershell
docker compose exec -T dev python3 -m unittest discover -s tests -p test_blueprint.py -v
docker compose exec -T dev xvfb-run -a python3 -m unittest discover -s tests -p test_room_ui.py -v
```

For UI changes check the actual displayed state and controls at laptop size. For protocol changes cover invalid arguments, wrong roles, stale state and retries. Use `ruff check client tests tools` and `ruff format --check client tests tools` for Python. C formatting follows `.clang-format`. State which checks ran and whether a second physical machine was involved.
