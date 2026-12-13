#include "handlers.h"

static const char SQL_SNAPSHOT_ITEM[] =
    "INSERT INTO "
    "attempt_items(attempt_id,question_id,position,prompt,choices_json,correct_choice,explanation,topic_"
    "id,difficulty) VALUES(?,?,?,?,?,?,?,?,?)";

// Lúc chấm phải dùng đúng nội dung và đáp án tại thời điểm phát đề.
static int snapshot(App *a, int64_t id, cJSON *questions) {
    cJSON *q;
    int pos = 0;
    cJSON_ArrayForEach(q, questions) {
        if (db_run(a, SQL_SNAPSHOT_ITEM, "iiissssis", I(id), I(jint(q, "id")), I(++pos),
                   jstr(q, "prompt"), jstr(q, "choices_json"), jstr(q, "correct_choice"),
                   jstr(q, "explanation"), I(jint(q, "topic_id")), jstr(q, "difficulty")) != SQLITE_OK)
            return 0;
    }
    return 1;
}

static const char SQL_CREATE_TIMED_ATTEMPT[] =
    "INSERT INTO attempts(assessment_id,user_id,ordinal,status,started_at,deadline_at) "
    "VALUES(?,?,?,'ACTIVE',?,?)";
static const char SQL_CREATE_UNTIMED_ATTEMPT[] =
    "INSERT INTO attempts(assessment_id,user_id,ordinal,status,started_at) VALUES(?,?,?,'ACTIVE',?)";

int64_t new_attempt(App *a, int64_t exam, int64_t user, int64_t ordinal, int64_t start, int64_t deadline,
                    cJSON *questions) {
    int rc = deadline
                 ? db_run(a, SQL_CREATE_TIMED_ATTEMPT, "iiiii", I(exam), I(user), I(ordinal), I(start),
                          I(deadline))
                 : db_run(a, SQL_CREATE_UNTIMED_ATTEMPT, "iiii", I(exam), I(user), I(ordinal), I(start));
    if (rc != SQLITE_OK)
        return 0;
    int64_t id = sqlite3_last_insert_rowid(a->db);
    return snapshot(a, id, questions) ? id : 0;
}

cJSON *started(int64_t id, int64_t exam, int64_t deadline) {
    cJSON *out = object();
    num(out, "id", id);
    num(out, "attempt_id", id);
    num(out, "assessment_id", exam);
    if (deadline)
        num(out, "deadline_at", deadline);
    else
        cJSON_AddNullToObject(out, "deadline_at");
    return ok(out);
}
