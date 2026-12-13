import json
import random


def insert(db, table, **fields):
    names = ",".join(fields)
    marks = ",".join("?" for _ in fields)
    return db.execute(f"INSERT INTO {table}({names}) VALUES({marks})", tuple(fields.values())).lastrowid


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
