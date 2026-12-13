# Online Multiple-Choice Testing Application

Group 1 · Network Programming · HUST

Teachers run live quizzes and assign homework. Students can also practise on their own.
The Tkinter client uses a persistent TCP connection to a C server on Linux. The server
selects approved questions, saves answers, enforces deadlines and scores attempts in SQLite.

## Run on separate computers

On the Windows host, start Docker Desktop in Linux container mode. In PowerShell at the project root run

```powershell
.\scripts\start-lan.ps1
```

The script compiles the server and prints the host addresses. It initializes demo accounts
only for an empty LAN database. The initial password is kept locally in
`build/lan/password.txt`. Existing data survives a restart. Running this script again
recreates the server container and disconnects clients, so start it before the demonstration.

Each participant opens OnlineTestingClient.exe or runs the following with Python 3 and Tk installed.

```powershell
.\scripts\run-client.ps1 -ServerHost 192.168.1.13
```

Replace the example IP with the host's current IPv4 address. Port 5051 must be reachable.
Use 127.0.0.1 only on the host itself. Sign in with separate accounts such as admin, teacher,
student1 and student2. The demo uses plaintext TCP on a trusted LAN. Use demo credentials.

For a local rehearsal, `.\scripts\open-demo.ps1` opens four client windows.
The optional `.\scripts\reset-demo.ps1` archives and clears the development database only.
The LAN server uses a separate volume.

## Find the implementation

| Question | Source |
| --- | --- |
| How is a TCP frame received and processed? | [main.c](server/main.c) · serve, process, send_json |
| How are typed errors sent to clients? | [errors.h](server/shared/errors.h) · ErrorCode, AppError and [errors.c](server/shared/errors.c) · fail, fail_with_details |
| Who may execute a command? | [access.c](server/shared/access.c), [auth.c](server/features/accounts/auth.c), [admin.c](server/features/accounts/admin.c) |
| How are questions reviewed and homework assigned? | [questions.c](server/features/questions/questions.c), [homework.c](server/features/homework/homework.c) |
| How does a balanced paper meet topic and difficulty requirements? | [blueprint.c](server/features/questions/blueprint.c) · quotas, assign_one, blueprint_draw |
| How is a saved answer scored at the deadline? | [answers.c](server/features/attempts/answers.c), [scoring.c](server/features/attempts/scoring.c), [results.c](server/features/attempts/results.c) · attempt_write, exam_tick, finalize, visibility |
| Where are constraints and transactions defined? | [app-schema.sql](server/app-schema.sql), [db.c](server/shared/db.c), [main.c](server/main.c) |
| How does Tk receive responses? | [network.py](client/shared/network.py), [controller.py](client/shared/controller.py) |
| Where are the role-specific screens? | [boundaries.py](client/shared/boundaries.py), [admin.py](client/features/admin.py), [classes.py](client/features/classes.py), [questions.py](client/features/questions.py) |
| Where does a student take a test? | [blueprint.py](client/features/blueprint.py), [rooms.py](client/features/rooms.py), [attempts.py](client/features/attempts.py), [reports.py](client/features/reports.py) |

## Build and verify

```powershell
docker compose up -d --build dev
docker compose exec -T dev make test
python tools/check_windows_ui.py
```

The suite starts isolated C processes with disposable databases. The Windows UI check
uses the dev image and compiled binary from the previous steps. It opens Tk windows
and saves captures under build/windows-ui. Run it on an interactive Windows desktop.

To rebuild the standalone executable use PowerShell 7 and 64-bit Python with Tcl/Tk.
Run `.\scripts\build-client.ps1`. Generated packages are placed in dist.

For formatting, run `ruff check client tests tools`, `ruff format --check client tests tools`
and `clang-format --dry-run --Werror server/main.c server/shared/*.[ch] server/features/*.h server/features/*/*.c` from a shell that expands globs.
GCC treats warnings as errors in the default build.

## Team responsibilities

| Member | Student ID | Main responsibilities |
| --- | --- | --- |
| Trần Anh Dũng | 20226031 | Integration, stream framing, sessions, access, scoring and logging |
| Trần Hữu Đức | 20225963 | Socket I/O and room lifecycle |
| Trần Cao Phong | 20226061 | Accounts, question selection, room discovery and answer changes |
| Lê Diễm Hằng | 20225970 | Desktop GUI, practice, results, history and charts |
