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
import ipaddress
import json
import os
import random
import sqlite3
import time
from contextlib import closing
from pathlib import Path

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


def variant(topic, rng):
    """Parameterised textbook exercises; no application data is embedded in the GUI."""
    kind = rng.randrange(4)
    n = rng.randrange(5, 500)
    if topic == 1:
        if kind == 0:
            prefix = rng.randrange(20, 30)
            net = ipaddress.ip_network(
                f"10.{rng.randrange(256)}.{rng.randrange(256)}.0/{prefix}", strict=False
            )
            correct = net.num_addresses - 2
            return (
                f"How many usable host addresses does {net} have in a conventional IPv4 subnet?",
                str(correct),
                [str(correct + 2), str(correct + 1), str(correct // 2)],
                f"There are 2^(32-{prefix}) addresses; reserve the network and broadcast addresses, leaving {correct}.",
            )
        if kind == 1:
            received = rng.randrange(1, n)
            return (
                f"A TCP frame contains {n} bytes. The first recv() returns {received} bytes. How many frame bytes remain?",
                str(n - received),
                [str(n), str(n + received), str(n - received + 1)],
                f"TCP is a byte stream: the application must still read {n} - {received} = {n - received} bytes.",
            )
        if kind == 2:
            sent = rng.randrange(1, n)
            return (
                f"send() accepts {sent} bytes from a {n}-byte buffer. What offset should the next send() use?",
                str(sent),
                [str(n), str(n + sent), "0"],
                f"Advance by the {sent} bytes successfully sent, then send the remaining {n - sent} bytes.",
            )
        bits = rng.randrange(4, 15)
        return (
            f"An IPv4 subnet has {bits} host bits. What is its prefix length?",
            str(32 - bits),
            [str(bits), str(31 - bits), str(33 - bits)],
            f"IPv4 has 32 bits, so the prefix is 32 - {bits} = {32 - bits}.",
        )
    if topic == 2:
        if kind == 0:
            width = rng.choice([2, 4, 8])
            return (
                f"On a platform where sizeof(int) is {width}, how many bytes does int values[{n}] occupy?",
                str(n * width),
                [str(n), str(n + width), str(n * width + width)],
                f"An array has {n} elements of {width} bytes each: {n * width} bytes.",
            )
        if kind == 1:
            return (
                f"A C string has {n} visible ASCII characters. What is the minimum buffer size including the terminator?",
                str(n + 1),
                [str(n), str(n + 2), str(2 * n)],
                f"Allocate {n} character bytes plus one null terminator: {n + 1} bytes.",
            )
        if kind == 2:
            divisor = rng.randrange(2, 10)
            return (
                f"What is the result of the C integer expression {n} % {divisor}?",
                str(n % divisor),
                [
                    str(n % divisor + divisor),
                    str(n % divisor + 2 * divisor),
                    str(n % divisor + 3 * divisor),
                ],
                f"The % operator gives the remainder; {n} = {n // divisor} * {divisor} + {n % divisor}.",
            )
        start = rng.randrange(1, 20)
        return (
            f"How many iterations run in for (int i = {start}; i < {start + n}; ++i)?",
            str(n),
            [str(n - 1), str(n + 1), str(start + n)],
            f"The upper bound is exclusive, so the loop runs {start + n} - {start} = {n} times.",
        )
    if kind == 0:
        page = rng.choice([1024, 4096, 8192])
        size = n * page + rng.randrange(1, page)
        return (
            f"With {page}-byte pages, how many pages are needed to store {size} bytes?",
            str(n + 1),
            [str(n), str(n + 2), str(n + 3)],
            f"Round {size}/{page} upward: {n + 1} pages are needed.",
        )
    if kind == 1:
        threads = rng.randrange(2, 10)
        return (
            f"{threads} threads each increment a mutex-protected counter {n} times, starting at zero. What is the final value?",
            str(threads * n),
            [str(n), str(threads + n), str(threads * n + 1)],
            f"The mutex prevents lost updates, so {threads} * {n} = {threads * n}.",
        )
    if kind == 2:
        total = rng.randrange(2, 10)
        return (
            f"{total} CPU tasks each need {n} ms with no idle time or switching cost. What is total CPU work in ms?",
            str(total * n),
            [str(n), str(total + n), str(total * n + total)],
            f"Total work is the sum of all {total} tasks: {total * n} ms.",
        )
    quantum = rng.randrange(2, 20)
    return (
        f"A CPU-bound task needs {n} ms. With round-robin quantum {quantum} ms, how many time slices are required?",
        str((n + quantum - 1) // quantum),
        [
            str((n + quantum - 1) // quantum + 1),
            str((n + quantum - 1) // quantum + 2),
            str((n + quantum - 1) // quantum + 3),
        ],
        f"Round the division upward: ceil({n}/{quantum}) = {(n + quantum - 1) // quantum}.",
    )


def question_rows(count, seed):
    rng = random.Random(seed)
    bank = json.loads((ROOT / "tools/demo_bank.json").read_text(encoding="utf-8"))
    used = set()
    for index in range(count):
        topic = index % 3 + 1
        if index < 24 and index % 2 == 0:
            item = bank[(topic - 1) * 8 + index // 3]
            prompt, correct = item["prompt"], item["choices"][item["correct_choice"]]
            distractors = [v for k, v in item["choices"].items() if k != item["correct_choice"]]
            explanation = item["explanation"]
        else:
            while True:
                prompt, correct, distractors, explanation = variant(topic, rng)
                if prompt not in used and len(set([correct] + distractors)) == 4:
                    break
        used.add(prompt)
        options = [correct] + distractors
        rng.shuffle(options)
        yield (
            topic,
            ("EASY", "MEDIUM", "HARD")[(index // 3) % 3],
            prompt,
            json.dumps(dict(zip("ABCD", options))),
            "ABCD"[options.index(correct)],
            explanation,
        )


def insert(db, table, **fields):
    names = ",".join(fields)
    marks = ",".join("?" for _ in fields)
    return db.execute(f"INSERT INTO {table}({names}) VALUES({marks})", tuple(fields.values())).lastrowid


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


def scenarios(db, teachers, students, questions, seed, now, suffix):
    """Consistent synthetic classes, multi-target homework, rooms and past attempts."""
    rng = random.Random(seed ^ 0xD3A0)
    classes = []
    for index, name in enumerate(
        ("Network programming A", "Network programming B", "Operating systems")
    ):
        owner = teachers[0] if index < 2 else teachers[-1]
        cls = insert(
            db,
            "classes",
            name="Demo: " + name,
            description="Synthetic classroom for demonstration; no real student results.",
            privacy=("PUBLIC", "RESTRICTED", "PRIVATE")[index],
            code=f"DEMO{suffix.upper()}C{index + 1}",
            owner_id=owner,
            created_at=now - 7 * 86400,
        )
        classes.append(cls)
        for pos, student in enumerate(students):
            if index == 0 or pos % 2 == index % 2:
                insert(
                    db,
                    "class_members",
                    class_id=cls,
                    user_id=student,
                    status="ACTIVE",
                    joined_at=now - 6 * 86400,
                )
    count = min(10, len(questions))
    homework = insert(
        db,
        "assessments",
        mode="HOMEWORK",
        title="Demo: multi-class TCP homework",
        owner_id=teachers[0],
        question_count=count,
        duration_seconds=1800,
        opens_at=now - 86400,
        due_at=now + 7 * 86400,
        quota=3,
        grade_policy="BEST",
        release_policy="AFTER_CLOSE",
        status="PUBLISHED",
        created_at=now - 86400,
    )
    for cls in classes[:2]:
        insert(db, "assessment_targets", assessment_id=homework, class_id=cls)
        for (student,) in db.execute(
            "SELECT user_id FROM class_members WHERE class_id=? AND status='ACTIVE'", (cls,)
        ).fetchall():
            db.execute(
                "INSERT OR IGNORE INTO recipients(assessment_id,user_id,assigned_at) VALUES(?,?,?)",
                (homework, student, now - 86400),
            )
            insert(db, "recipient_classes", assessment_id=homework, user_id=student, class_id=cls)
    for student in students:
        insert(
            db,
            "notifications",
            user_id=student,
            event="HOMEWORK_ASSIGNED",
            data_json=json.dumps(
                dict(
                    id=homework,
                    assessment_id=homework,
                    title="Demo: multi-class TCP homework",
                    synthetic=True,
                )
            ),
            created_at=now - 86400,
        )
    room = insert(
        db,
        "assessments",
        mode="ROOM",
        title="Demo: socket review waiting room",
        owner_id=teachers[0],
        class_id=classes[0],
        question_count=count,
        duration_seconds=900,
        opens_at=now,
        privacy="RESTRICTED",
        access_code="DEMO-ROOM" + suffix.upper(),
        capacity=min(100, max(10, len(students))),
        status="WAITING",
        created_at=now,
    )
    for student in students[: min(5, len(students))]:
        insert(db, "room_members", assessment_id=room, user_id=student, joined_at=now)
    for index, student in enumerate(students):
        for sequence in range(2):
            started = now - (2 - sequence) * 86400 - index * 60
            practice = insert(
                db,
                "assessments",
                mode="PRACTICE",
                title=f"Demo: practice session {sequence + 1}",
                owner_id=student,
                question_count=count,
                duration_seconds=1200,
                opens_at=started,
                privacy="PRIVATE",
                release_policy="IMMEDIATE",
                status="FINISHED",
                created_at=started,
            )
            finished_attempt(db, practice, student, questions, count, rng, started)
        if index % 2 == 0:
            attempt = finished_attempt(
                db, homework, student, questions, count, rng, now - 3600 - index * 30
            )
            insert(
                db,
                "notifications",
                user_id=teachers[0],
                event="HOMEWORK_SUBMITTED",
                data_json=json.dumps(
                    dict(attempt_id=attempt, assessment_id=homework, user_id=student, synthetic=True)
                ),
                created_at=now - 1800,
            )


def finished_attempt(db, assessment, student, questions, count, rng, started):
    ordinal = db.execute(
        "SELECT count(*)+1 FROM attempts WHERE assessment_id=? AND user_id=?", (assessment, student)
    ).fetchone()[0]
    finished = started + rng.randrange(120, 600)
    duration, due = db.execute(
        "SELECT duration_seconds,due_at FROM assessments WHERE id=?", (assessment,)
    ).fetchone()
    deadline = started + duration
    if due is not None:
        deadline = min(deadline, due)
    attempt = insert(
        db,
        "attempts",
        assessment_id=assessment,
        user_id=student,
        ordinal=ordinal,
        status="ACTIVE",
        started_at=started,
        deadline_at=deadline,
    )
    accuracy = rng.uniform(0.4, 0.95)
    for position, question in enumerate(rng.sample(questions, count), start=1):
        row = db.execute(
            "SELECT prompt,choices_json,correct_choice,explanation,topic_id,difficulty FROM questions WHERE id=?",
            (question,),
        ).fetchone()
        insert(
            db,
            "attempt_items",
            attempt_id=attempt,
            question_id=question,
            position=position,
            **dict(
                zip(
                    (
                        "prompt",
                        "choices_json",
                        "correct_choice",
                        "explanation",
                        "topic_id",
                        "difficulty",
                    ),
                    row,
                )
            ),
        )
        choice = (
            row[2] if rng.random() < accuracy else rng.choice([key for key in "ABCD" if key != row[2]])
        )
        insert(
            db,
            "answers",
            attempt_id=attempt,
            question_id=question,
            choice=choice,
            updated_at=finished - 1,
        )
    correct = db.execute(
        """SELECT count(*) FROM attempt_items q JOIN answers r USING(attempt_id,question_id)
                            WHERE q.attempt_id=? AND q.correct_choice=r.choice""",
        (attempt,),
    ).fetchone()[0]
    valid = db.execute("SELECT count(*) FROM attempt_items WHERE attempt_id=?", (attempt,)).fetchone()[0]
    db.execute(
        "UPDATE attempts SET status='FINALIZED',finalized_at=?,end_reason='MANUAL',correct_count=?,valid_count=?,score=? WHERE id=?",
        (finished, correct, valid, 100.0 * correct / valid, attempt),
    )
    insert(
        db,
        "notifications",
        user_id=student,
        event="ATTEMPT_FINALIZED",
        data_json=json.dumps(
            dict(attempt_id=attempt, assessment_id=assessment, end_reason="MANUAL", synthetic=True)
        ),
        created_at=finished,
    )
    return attempt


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
