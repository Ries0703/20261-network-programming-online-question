PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS users(
 id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE UNIQUE,
 password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN('ADMIN','TEACHER','STUDENT')),
 active INTEGER NOT NULL DEFAULT 1 CHECK(active IN(0,1)), created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions(
 id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),token_hash TEXT NOT NULL UNIQUE,
 expires_at INTEGER NOT NULL,ended_at INTEGER
);
CREATE TABLE IF NOT EXISTS topics(
 id INTEGER PRIMARY KEY,name TEXT NOT NULL COLLATE NOCASE UNIQUE,status TEXT NOT NULL DEFAULT 'APPROVED'
 CHECK(status IN('APPROVED','PENDING')),creator_id INTEGER REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS questions(
 id INTEGER PRIMARY KEY,version INTEGER NOT NULL DEFAULT 1,topic_id INTEGER NOT NULL REFERENCES topics(id),
 difficulty TEXT NOT NULL CHECK(difficulty IN('EASY','MEDIUM','HARD')),prompt TEXT NOT NULL,
 choices_json TEXT NOT NULL,correct_choice TEXT NOT NULL CHECK(correct_choice IN('A','B','C','D')),
 explanation TEXT NOT NULL DEFAULT '',status TEXT NOT NULL DEFAULT 'PENDING'
 CHECK(status IN('DRAFT','PENDING','APPROVED','REJECTED','REVISION_REQUIRED')),
 creator_id INTEGER NOT NULL REFERENCES users(id),review_comment TEXT NOT NULL DEFAULT '',created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS classes(
 id INTEGER PRIMARY KEY,name TEXT NOT NULL,description TEXT NOT NULL DEFAULT '',
 privacy TEXT NOT NULL CHECK(privacy IN('PUBLIC','PRIVATE','RESTRICTED')),code TEXT NOT NULL UNIQUE,
 owner_id INTEGER NOT NULL REFERENCES users(id),created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS class_members(
 class_id INTEGER NOT NULL REFERENCES classes(id),user_id INTEGER NOT NULL REFERENCES users(id),
 status TEXT NOT NULL CHECK(status IN('PENDING','ACTIVE')),joined_at INTEGER NOT NULL,
 PRIMARY KEY(class_id,user_id)
);
CREATE TABLE IF NOT EXISTS assessments(
 id INTEGER PRIMARY KEY,mode TEXT NOT NULL CHECK(mode IN('HOMEWORK','ROOM','PRACTICE')),
 title TEXT NOT NULL,owner_id INTEGER NOT NULL REFERENCES users(id),class_id INTEGER REFERENCES classes(id),
 question_count INTEGER NOT NULL CHECK(question_count BETWEEN 1 AND 100),duration_seconds INTEGER,
 opens_at INTEGER NOT NULL DEFAULT 0,due_at INTEGER,quota INTEGER NOT NULL DEFAULT 1 CHECK(quota BETWEEN 1 AND 10),
 grade_policy TEXT NOT NULL DEFAULT 'FIRST' CHECK(grade_policy IN('FIRST','LATEST','BEST')),
 release_policy TEXT NOT NULL DEFAULT 'AFTER_CLOSE' CHECK(release_policy IN('AFTER_CLOSE','IMMEDIATE','MANUAL')),
 released_at INTEGER,topic_id INTEGER REFERENCES topics(id),difficulty TEXT,
 privacy TEXT NOT NULL DEFAULT 'PUBLIC' CHECK(privacy IN('PUBLIC','PRIVATE','RESTRICTED')),
 access_code TEXT NOT NULL DEFAULT '',capacity INTEGER NOT NULL DEFAULT 50 CHECK(capacity BETWEEN 1 AND 100),
 status TEXT NOT NULL CHECK(status IN('DRAFT','WAITING','PUBLISHED','ONGOING','FINISHED','CANCELLED')),
 started_at INTEGER,deadline_at INTEGER,created_at INTEGER NOT NULL,
 CHECK(duration_seconds IS NULL OR duration_seconds BETWEEN 1 AND 7200)
);
CREATE TABLE IF NOT EXISTS assessment_targets(
 assessment_id INTEGER NOT NULL REFERENCES assessments(id),class_id INTEGER NOT NULL REFERENCES classes(id),
 PRIMARY KEY(assessment_id,class_id)
);
CREATE TABLE IF NOT EXISTS recipients(
 assessment_id INTEGER NOT NULL REFERENCES assessments(id),user_id INTEGER NOT NULL REFERENCES users(id),
 status TEXT NOT NULL DEFAULT 'REQUIRED' CHECK(status IN('REQUIRED','EXEMPT','VOID')),assigned_at INTEGER NOT NULL,
 PRIMARY KEY(assessment_id,user_id)
);
CREATE TABLE IF NOT EXISTS recipient_classes(
 assessment_id INTEGER NOT NULL,user_id INTEGER NOT NULL,class_id INTEGER NOT NULL REFERENCES classes(id),
 PRIMARY KEY(assessment_id,user_id,class_id),
 FOREIGN KEY(assessment_id,user_id) REFERENCES recipients(assessment_id,user_id)
);
CREATE TABLE IF NOT EXISTS room_members(
 assessment_id INTEGER NOT NULL REFERENCES assessments(id),user_id INTEGER NOT NULL REFERENCES users(id),
 joined_at INTEGER NOT NULL,PRIMARY KEY(assessment_id,user_id)
);
CREATE TABLE IF NOT EXISTS attempts(
 id INTEGER PRIMARY KEY,assessment_id INTEGER NOT NULL REFERENCES assessments(id),user_id INTEGER NOT NULL REFERENCES users(id),
 ordinal INTEGER NOT NULL CHECK(ordinal>0),status TEXT NOT NULL DEFAULT 'ACTIVE'
 CHECK(status IN('ACTIVE','FINALIZED','ABANDONED','VOID')),started_at INTEGER NOT NULL,deadline_at INTEGER,
 finalized_at INTEGER,end_reason TEXT,correct_count INTEGER,valid_count INTEGER,score REAL,
 UNIQUE(assessment_id,user_id,ordinal)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_attempt ON attempts(assessment_id,user_id) WHERE status='ACTIVE';
CREATE TABLE IF NOT EXISTS attempt_items(
 attempt_id INTEGER NOT NULL REFERENCES attempts(id),question_id INTEGER NOT NULL REFERENCES questions(id),
 position INTEGER NOT NULL,prompt TEXT NOT NULL,choices_json TEXT NOT NULL,correct_choice TEXT NOT NULL,
 explanation TEXT NOT NULL,topic_id INTEGER NOT NULL REFERENCES topics(id),difficulty TEXT NOT NULL,
 PRIMARY KEY(attempt_id,question_id),UNIQUE(attempt_id,position)
);
CREATE TABLE IF NOT EXISTS answers(
 attempt_id INTEGER NOT NULL,question_id INTEGER NOT NULL,choice TEXT NOT NULL CHECK(choice IN('A','B','C','D')),
 updated_at INTEGER NOT NULL,PRIMARY KEY(attempt_id,question_id),
 FOREIGN KEY(attempt_id,question_id) REFERENCES attempt_items(attempt_id,question_id)
);
CREATE TABLE IF NOT EXISTS notifications(
 id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),event TEXT NOT NULL,
 data_json TEXT NOT NULL,created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS audit(
 id INTEGER PRIMARY KEY,actor_id INTEGER REFERENCES users(id),action TEXT NOT NULL,resource_id INTEGER,
 detail TEXT NOT NULL DEFAULT '',created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS request_traces(
 id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,command TEXT NOT NULL,
 request_id INTEGER NOT NULL,result TEXT NOT NULL,duration_ms INTEGER NOT NULL,created_at INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS trim_request_traces AFTER INSERT ON request_traces
BEGIN
 DELETE FROM request_traces WHERE id <= NEW.id - 5000;
END;
CREATE INDEX IF NOT EXISTS notifications_user ON notifications(user_id,id);
CREATE INDEX IF NOT EXISTS attempts_owner ON attempts(user_id,id);
CREATE INDEX IF NOT EXISTS active_deadlines ON attempts(deadline_at) WHERE status='ACTIVE';

CREATE TABLE IF NOT EXISTS selection_rules(
 assessment_id INTEGER PRIMARY KEY REFERENCES assessments(id) ON DELETE CASCADE,
 rule_json TEXT NOT NULL
);
