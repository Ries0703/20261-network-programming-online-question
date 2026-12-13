#!/usr/bin/env python3
"""Generate explicitly requested synthetic fixtures in an offline SQLite database.

Run in the Linux development container (stdlib Python + libsodium). Stop the C
server first. Existing rows are refused unless --append or --reset is explicit.
--reset makes and verifies a SQLite backup before replacing rows. All marks in
the generated history are derived from frozen question items and selected answers.
Passwords are salted by libsodium, so their bytes intentionally vary between runs.
"""

import argparse
import ctypes
import ctypes.util
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

if __package__:
    from .demo_questions import question_rows
    from .demo_scenarios import insert, scenarios
else:
    from demo_questions import question_rows
    from demo_scenarios import insert, scenarios

ROOT = Path(__file__).resolve().parents[1]
TABLES = (
    "selection_rules",
    "answers",
    "attempt_items",
    "attempts",
    "recipient_classes",
    "recipients",
    "assessment_targets",
    "room_members",
    "assessments",
    "class_members",
    "classes",
    "notifications",
    "audit",
    "request_traces",
    "questions",
    "topics",
    "sessions",
    "users",
)


def sodium():
    try:
        lib = ctypes.CDLL(ctypes.util.find_library("sodium") or "libsodium.so.23")
    except OSError as exc:
        raise RuntimeError(
            "libsodium is required; run this script inside the Linux development container"
        ) from exc
    lib.sodium_init.restype = ctypes.c_int
    if lib.sodium_init() < 0:
        raise RuntimeError("libsodium initialization failed")
    lib.crypto_pwhash_str.argtypes = [
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_ulonglong,
        ctypes.c_ulonglong,
        ctypes.c_size_t,
    ]
    lib.crypto_pwhash_str.restype = ctypes.c_int
    lib.crypto_pwhash_str_verify.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_ulonglong]
    lib.crypto_pwhash_str_verify.restype = ctypes.c_int
    lib.crypto_pwhash_strbytes.restype = ctypes.c_size_t
    lib.crypto_pwhash_opslimit_interactive.restype = ctypes.c_ulonglong
    lib.crypto_pwhash_memlimit_interactive.restype = ctypes.c_size_t
    return lib


def hash_password(password):
    lib = sodium()
    encoded = password.encode("utf-8")
    output = ctypes.create_string_buffer(lib.crypto_pwhash_strbytes())
    if (
        lib.crypto_pwhash_str(
            output,
            encoded,
            len(encoded),
            lib.crypto_pwhash_opslimit_interactive(),
            lib.crypto_pwhash_memlimit_interactive(),
        )
        != 0
    ):
        raise RuntimeError("libsodium password hashing failed")
    return output.value.decode("ascii")


def verify_password(encoded, password):
    raw = password.encode("utf-8")
    return sodium().crypto_pwhash_str_verify(encoded.encode("ascii"), raw, len(raw)) == 0


def generate_database(
    path,
    seed=20226031,
    questions=24,
    students=2,
    teachers=2,
    fixtures_only=True,
    password="Demo123!",
    reset=False,
    now=None,
    append=False,
):
    """Create explicit fixtures; fixture IDs are stable in a new database.

    Returns a summary including the verified backup path when --reset was used.
    Validation occurs before opening or changing the target database.
    """
    for name, value, low, high in [
        ("questions", questions, 1, 10000),
        ("students", students, 1, 1000),
        ("teachers", teachers, 1, 100),
    ]:
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ValueError(f"{name} must be an integer between {low} and {high}")
    if reset and append:
        raise ValueError("--reset and --append cannot be combined")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError("seed must be an integer")
    if (
        not isinstance(password, str)
        or not 8 <= len(password.encode("utf-8")) <= 128
        or "\0" in password
    ):
        raise ValueError("password must contain 8 to 128 UTF-8 bytes without null characters")
    now = int(time.time()) if now is None else int(now)
    if now < 100000 or now > 253402000000:
        raise ValueError("now must be a Unix timestamp after the first day of 1970")
    # Resolve library errors before touching any existing data.
    encoded_password = hash_password(password)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_path = None
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("database integrity check failed; refusing to modify it")
        existing = [
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        nonempty = any(
            db.execute('SELECT EXISTS(SELECT 1 FROM "' + name.replace('"', '""') + '")').fetchone()[0]
            for name in existing
        )
        if nonempty and not (append or reset):
            raise ValueError("refusing nonempty database; use --append or --reset explicitly")
        if reset and nonempty:
            unknown = set(existing) - set(TABLES)
            if unknown:
                raise ValueError("refusing reset of unrecognized tables: " + ", ".join(sorted(unknown)))
            backup_path = path.with_name(path.name + f".backup-{time.time_ns()}.sqlite3")
            with closing(sqlite3.connect(backup_path)) as backup:
                db.backup(backup)
                if backup.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("backup integrity check failed; original database unchanged")
            os.chmod(backup_path, 0o600)
        db.executescript((ROOT / "server/app-schema.sql").read_text(encoding="utf-8"))
        db.execute("BEGIN IMMEDIATE")
        if reset:
            for table in TABLES:
                db.execute(f"DELETE FROM {table}")
        run = 1
        while db.execute(
            "SELECT 1 FROM users WHERE username=?", ("admin" if run == 1 else f"admin_demo{run}",)
        ).fetchone():
            run += 1
        suffix = "" if run == 1 else f"_demo{run}"
        admin = insert(
            db,
            "users",
            username="admin" + suffix,
            password_hash=encoded_password,
            role="ADMIN",
            created_at=now,
        )
        teacher_ids = [
            insert(
                db,
                "users",
                username=("teacher" if i == 0 else f"teacher{i + 1}") + suffix,
                password_hash=encoded_password,
                role="TEACHER",
                created_at=now,
            )
            for i in range(teachers)
        ]
        student_ids = [
            insert(
                db,
                "users",
                username=f"student{i + 1}" + suffix,
                password_hash=encoded_password,
                role="STUDENT",
                created_at=now,
            )
            for i in range(students)
        ]
        topics = []
        for name in ("Networking", "C programming", "Operating systems"):
            db.execute(
                "INSERT OR IGNORE INTO topics(name,status,creator_id) VALUES(?,'APPROVED',?)",
                (name, admin),
            )
            topics.append(db.execute("SELECT id FROM topics WHERE name=?", (name,)).fetchone()[0])
        question_ids = []
        for topic, difficulty, prompt, choices, key, explanation in question_rows(questions, seed):
            question_ids.append(
                insert(
                    db,
                    "questions",
                    topic_id=topics[topic - 1],
                    difficulty=difficulty,
                    prompt=prompt,
                    choices_json=choices,
                    correct_choice=key,
                    explanation=explanation,
                    status="APPROVED",
                    creator_id=teacher_ids[(topic - 1) % teachers],
                    created_at=now,
                )
            )
        if not fixtures_only:
            scenarios(db, teacher_ids, student_ids, question_ids, seed, now, suffix)
            insert(
                db,
                "audit",
                actor_id=admin,
                action="DEMO_FIXTURES_GENERATED",
                detail=json.dumps(
                    dict(
                        synthetic=True,
                        seed=seed,
                        questions=questions,
                        students=students,
                        teachers=teachers,
                        fixtures_only=False,
                    )
                ),
                created_at=now,
            )
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("generated fixtures violate database foreign keys")
        db.commit()
    os.chmod(path, 0o600)
    return dict(
        db=str(path),
        seed=seed,
        questions=questions,
        students=students,
        teachers=teachers,
        fixtures_only=fixtures_only,
        backup=str(backup_path) if backup_path else None,
        username_suffix=suffix,
        synthetic=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        type=Path,
        default=Path(os.environ.get("APP_DATA_DIR", "/var/lib/online-testing-app"))
        / "testing-app.sqlite3",
    )
    parser.add_argument("--seed", type=int, default=20226031)
    parser.add_argument("--questions", type=int, default=60)
    parser.add_argument("--students", type=int, default=12)
    parser.add_argument("--teachers", type=int, default=2)
    parser.add_argument("--fixtures-only", action="store_true")
    parser.add_argument(
        "--now", type=int, help="Fixed Unix timestamp for repeatable scenarios; defaults to current time"
    )
    parser.add_argument(
        "--password-env",
        metavar="ENV_NAME",
        help="Read the account password from this environment variable",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--append", action="store_true")
    mode.add_argument("--reset", action="store_true")
    args = vars(parser.parse_args())
    name = args.pop("password_env")
    if name:
        if not os.environ.get(name):
            parser.error(f"password environment variable {name} is unset or empty")
        args["password"] = os.environ[name]
    args["path"] = args.pop("db")
    try:
        print(json.dumps(generate_database(**args), indent=2))
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
        parser.exit(2, f"Generation failed: {exc}\n")


if __name__ == "__main__":
    main()
