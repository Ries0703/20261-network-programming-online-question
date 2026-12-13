#include "app.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>

#define I(v) ((sqlite3_int64)(v))
static int eq(const char *a, const char *b) {
    return a && b && !strcmp(a, b);
}

static int64_t clock_now(Client *c) {
    return c->received_at ? c->received_at : (int64_t)time(NULL);
}

static cJSON *object(void) {
    return cJSON_CreateObject();
}

static cJSON *copy(const cJSON *v) {
    return v ? cJSON_Duplicate(v, 1) : cJSON_CreateNull();
}

static void num(cJSON *o, const char *k, int64_t v) {
    cJSON_AddNumberToObject(o, k, (double)v);
}

static cJSON *items(cJSON *rows) {
    cJSON *o = object();
    cJSON_AddItemToObject(o, "items", rows);
    return ok(o);
}

static const AppError ERR_INVALID_INPUT = {CODE_INVALID_INPUT, "Invalid request fields"};

static const AppError ERR_ACCESS_DENIED = {CODE_FORBIDDEN, "Access denied"};

static int teacher(Client *c) {
    return eq(c->role, "TEACHER");
}

static const char SQL_ASSESSMENT[] = "SELECT * FROM assessments WHERE id=?";

static cJSON *assessment(App *a, int64_t id) {
    return db_one(a, SQL_ASSESSMENT, "i", I(id));
}

static const char SQL_ATTEMPT_WITH_POLICY[] =
    "SELECT "
    "t.*,s.mode,s.title,s.owner_id,s.class_id,s.due_at,s.grade_policy,s.release_policy,s.released_at,s."
    "status AS assessment_status FROM attempts t JOIN assessments s ON s.id=t.assessment_id WHERE "
    "t.id=?";

static cJSON *attempt(App *a, int64_t id) {
    return db_one(a, SQL_ATTEMPT_WITH_POLICY, "i", I(id));
}

static int has(App *a, const char *sql, int64_t x, int64_t y) {
    cJSON *r = db_one(a, sql, "ii", I(x), I(y));
    int found = r != NULL;
    cJSON_Delete(r);
    return found;
}

static const char SQL_IS_ROOM_MEMBER[] =
    "SELECT 1 FROM room_members WHERE assessment_id=? AND user_id=?";

static int member(App *a, int64_t room, int64_t user) {
    return has(a, SQL_IS_ROOM_MEMBER, room, user);
}

static const char SQL_REQUIRED_RECIPIENT[] =
    "SELECT 1 FROM recipients WHERE assessment_id=? AND user_id=? AND status='REQUIRED'";
static const char SQL_ANY_RECIPIENT[] = "SELECT 1 FROM recipients WHERE assessment_id=? AND user_id=?";

static int recipient(App *a, int64_t exam, int64_t user, int required) {
    return has(a, required ? SQL_REQUIRED_RECIPIENT : SQL_ANY_RECIPIENT, exam, user);
}

static const char SQL_ACTIVE_CLASS_MEMBER[] =
    "SELECT 1 FROM class_members WHERE class_id=? AND user_id=? AND status='ACTIVE'";

static int class_member(App *a, int64_t cls, int64_t user) {
    return has(a, SQL_ACTIVE_CLASS_MEMBER, cls, user);
}

static int owns_attempt(Client *c, const cJSON *t) {
    return jint(t, "user_id") == c->user_id;
}

static const char SQL_UNMANAGED_TARGET[] = "SELECT 1 FROM assessment_targets x JOIN classes c ON "
                                           "c.id=x.class_id WHERE x.assessment_id=? AND c.owner_id<>?";
static const char SQL_OWNS_CLASS[] = "SELECT 1 FROM classes WHERE id=? AND owner_id=?";

static int reads_attempt(App *a, Client *c, const cJSON *t) {
    if (eq(c->role, "STUDENT") && owns_attempt(c, t))
        return 1;
    if (!teacher(c) || jint(t, "owner_id") != c->user_id || eq(jstr(t, "mode"), "PRACTICE"))
        return 0;
    if (eq(jstr(t, "mode"), "HOMEWORK") &&
        has(a, SQL_UNMANAGED_TARGET, jint(t, "assessment_id"), c->user_id))
        return 0;
    return !jint(t, "class_id") || has(a, SQL_OWNS_CLASS, jint(t, "class_id"), c->user_id);
}
// Điểm tổng có thể mở trước hạn. Đáp án chi tiết còn phải chờ đóng bài.
static void visibility(Client *c, const cJSON *t, int64_t now, int *score, int *feedback) {
    *score = *feedback = 0;
    if (!eq(jstr(t, "status"), "FINALIZED"))
        return;
    if (teacher(c) && jint(t, "owner_id") == c->user_id && !owns_attempt(c, t)) {
        *score = *feedback = 1;
        return;
    }
    if (eq(jstr(t, "mode"), "PRACTICE")) {
        *score = *feedback = 1;
        return;
    }
    int closed = eq(jstr(t, "mode"), "ROOM") ? eq(jstr(t, "assessment_status"), "FINISHED")
                                             : jint(t, "due_at") <= now;
    *score = jint(t, "released_at") > 0 || (closed && eq(jstr(t, "release_policy"), "AFTER_CLOSE"));
    *feedback = closed && *score;
}

static void hide_score(cJSON *t) {
    cJSON_DeleteItemFromObject(t, "score");
    cJSON_DeleteItemFromObject(t, "correct_count");
    cJSON_DeleteItemFromObject(t, "valid_count");
}

static const char SQL_PAPER_WITH_KEYS[] =
    "SELECT question_id,position,prompt,choices_json,topic_id,difficulty,correct_choice,explanation "
    "FROM attempt_items WHERE attempt_id=? ORDER BY position";
static const char SQL_PAPER_WITHOUT_KEYS[] =
    "SELECT question_id,position,prompt,choices_json,topic_id,difficulty FROM attempt_items WHERE "
    "attempt_id=? ORDER BY position";

static cJSON *paper(App *a, int64_t id, int feedback) {
    cJSON *rows = db_all(a, feedback ? SQL_PAPER_WITH_KEYS : SQL_PAPER_WITHOUT_KEYS, "i", I(id));
    cJSON *r;
    cJSON_ArrayForEach(r, rows) {
        cJSON *choices = cJSON_Parse(jstr(r, "choices_json"));
        cJSON_DeleteItemFromObject(r, "choices_json");
        cJSON_AddItemToObject(r, "choices", choices ? choices : object());
    }
    return rows;
}

static const AppError ERR_ATTEMPT_NOT_FOUND = {CODE_NOT_FOUND, "Attempt not found"};
static const AppError ERR_RESULT_NOT_READY = {CODE_RESULT_NOT_READY,
                                              "The learner has not finalized this attempt"};
static const char SQL_SAVED_ANSWERS[] =
    "SELECT question_id,choice FROM answers WHERE attempt_id=? ORDER BY question_id";

static cJSON *result(App *a, Client *c, int64_t id, int include_paper) {
    cJSON *t = attempt(a, id);
    if (!t)
        return fail(ERR_ATTEMPT_NOT_FOUND);
    if (!reads_attempt(a, c, t)) {
        cJSON_Delete(t);
        return fail(ERR_ACCESS_DENIED);
    }
    if (teacher(c) && !eq(jstr(t, "status"), "FINALIZED")) {
        cJSON_Delete(t);
        return fail(ERR_RESULT_NOT_READY);
    }
    int score, feedback;
    visibility(c, t, clock_now(c), &score, &feedback);
    if (!score)
        hide_score(t);
    cJSON *out = object();
    cJSON_AddItemToObject(out, "attempt", t);
    cJSON_AddBoolToObject(out, "score_visible", score);
    cJSON_AddBoolToObject(out, "feedback_visible", feedback);
    cJSON_AddItemToObject(out, "answers", db_all(a, SQL_SAVED_ANSWERS, "i", I(id)));
    if (include_paper || feedback)
        cJSON_AddItemToObject(out, "items", paper(a, id, feedback && !include_paper));
    return ok(out);
}

static const char SQL_FINALIZE_ACTIVE_ATTEMPT[] =
    "UPDATE attempts SET status='FINALIZED',finalized_at=?,end_reason=?,correct_count=(SELECT COUNT(*) "
    "FROM attempt_items q JOIN answers r ON r.attempt_id=q.attempt_id AND r.question_id=q.question_id "
    "WHERE q.attempt_id=attempts.id AND r.choice=q.correct_choice),valid_count=(SELECT COUNT(*) FROM "
    "attempt_items q WHERE q.attempt_id=attempts.id) WHERE id=? AND status='ACTIVE'";
static const char SQL_CALCULATE_SCORE[] =
    "UPDATE attempts SET score=CASE WHEN valid_count>0 THEN 100.0*correct_count/valid_count ELSE 0 END "
    "WHERE id=? AND status='FINALIZED' AND score IS NULL";
static const char SQL_CLOSE_PRACTICE[] =
    "UPDATE assessments SET status='FINISHED' WHERE mode='PRACTICE' AND id=(SELECT assessment_id FROM "
    "attempts WHERE id=? AND status='FINALIZED')";
static const char SQL_AUDIT_AUTO_FINALIZATION[] =
    "INSERT INTO audit(actor_id,action,resource_id,detail,created_at) "
    "VALUES(NULL,'ATTEMPT_FINALIZED',?,?,?)";

static void finalize(App *a, int64_t id, const char *reason, int64_t when) {
    // Submit và timer cùng đi qua đây. Chỉ lần chuyển từ ACTIVE mới ghi điểm và gửi thông báo.
    int rc = db_run(a, SQL_FINALIZE_ACTIVE_ATTEMPT, "isi", I(when), reason, I(id));
    if (rc != SQLITE_OK || !sqlite3_changes(a->db))
        return;
    db_run(a, SQL_CALCULATE_SCORE, "i", I(id));
    db_run(a, SQL_CLOSE_PRACTICE, "i", I(id));
    cJSON *t = attempt(a, id), *event = object();
    if (eq(reason, "MANUAL"))
        audit_log(a, jint(t, "user_id"), "ATTEMPT_FINALIZED", id, reason);
    else
        db_run(a, SQL_AUDIT_AUTO_FINALIZATION, "isi", I(id), reason, I(time(NULL)));
    num(event, "attempt_id", id);
    num(event, "assessment_id", jint(t, "assessment_id"));
    cJSON_AddStringToObject(event, "end_reason", reason);
    notify_user(a, jint(t, "user_id"), "ATTEMPT_FINALIZED", event);
    if (eq(jstr(t, "mode"), "HOMEWORK") && jint(t, "owner_id") != jint(t, "user_id")) {
        event = object();
        num(event, "attempt_id", id);
        num(event, "assessment_id", jint(t, "assessment_id"));
        num(event, "user_id", jint(t, "user_id"));
        notify_user(a, jint(t, "owner_id"), "HOMEWORK_SUBMITTED", event);
    }
    cJSON_Delete(t);
}

static const char SQL_ROOM_AUDIENCE[] = "SELECT user_id FROM room_members WHERE assessment_id=? UNION "
                                        "SELECT owner_id AS user_id FROM assessments WHERE id=?";

static void room_finished(App *a, int64_t id) {
    cJSON *users = db_all(a, SQL_ROOM_AUDIENCE, "ii", I(id), I(id)), *u;
    cJSON_ArrayForEach(u, users) {
        cJSON *event = object();
        num(event, "assessment_id", id);
        notify_user(a, jint(u, "user_id"), "ROOM_FINISHED", event);
    }
    cJSON_Delete(users);
}

static const char SQL_EXPIRED_ATTEMPTS[] = "SELECT id,deadline_at FROM attempts WHERE status='ACTIVE' "
                                           "AND deadline_at IS NOT NULL AND deadline_at<=?";
static const char SQL_EXPIRED_ROOMS[] =
    "SELECT id FROM assessments WHERE mode='ROOM' AND status='ONGOING' AND deadline_at<=?";
static const char SQL_FINISH_EXPIRED_ROOM[] =
    "UPDATE assessments SET status='FINISHED' WHERE id=? AND status='ONGOING'";
static const char SQL_CLOSE_DUE_HOMEWORK[] = "UPDATE assessments SET status='FINISHED' WHERE "
                                             "mode='HOMEWORK' AND status='PUBLISHED' AND due_at<=?";

void exam_tick(App *a) {
    int64_t now = (int64_t)time(NULL);
    cJSON *rows = db_all(a, SQL_EXPIRED_ATTEMPTS, "i", I(now));
    cJSON *r;
    cJSON_ArrayForEach(r, rows) finalize(a, jint(r, "id"), "TIMEOUT", jint(r, "deadline_at"));
    cJSON_Delete(rows);
    rows = db_all(a, SQL_EXPIRED_ROOMS, "i", I(now));
    cJSON_ArrayForEach(r, rows) {
        int64_t id = jint(r, "id");
        db_run(a, SQL_FINISH_EXPIRED_ROOM, "i", I(id));
        room_finished(a, id);
    }
    cJSON_Delete(rows);
    db_run(a, SQL_CLOSE_DUE_HOMEWORK, "i", I(now));
}

static int filters(cJSON *d, int64_t *topic, const char **difficulty) {
    cJSON *v = cJSON_GetObjectItemCaseSensitive(d, "topic_id");
    *topic = 0;
    *difficulty = jstr(d, "difficulty");
    if (v && !cJSON_IsNull(v) && !valid_int(d, "topic_id", 1, INT_MAX, topic))
        return 0;
    if (cJSON_GetObjectItemCaseSensitive(d, "difficulty") &&
        !cJSON_IsNull(cJSON_GetObjectItemCaseSensitive(d, "difficulty")) && !eq(*difficulty, "EASY") &&
        !eq(*difficulty, "MEDIUM") && !eq(*difficulty, "HARD"))
        return 0;
    return 1;
}

static const char *levels[] = {"EASY", "MEDIUM", "HARD"};
int selection_valid(App *a, cJSON *d, int64_t count) {
    cJSON *ids = cJSON_GetObjectItemCaseSensitive(d, "topic_ids");
    cJSON *mix = cJSON_GetObjectItemCaseSensitive(d, "difficulty_counts");
    if (ids) {
        if (cJSON_HasObjectItem(d, "topic_id") || !cJSON_IsArray(ids) || !cJSON_GetArraySize(ids) ||
            cJSON_GetArraySize(ids) > 100)
            return 0;
        cJSON *v;
        cJSON_ArrayForEach(v, ids) {
            if (!cJSON_IsNumber(v) || v->valuedouble < 1 || v->valuedouble > INT_MAX ||
                v->valuedouble != v->valueint)
                return 0;
            cJSON *topic = db_one(a, SQL_APPROVED_TOPIC, "i", I(v->valueint));
            if (!topic)
                return 0;
            cJSON_Delete(topic);
        }
    }
    if (mix) {
        if (cJSON_HasObjectItem(d, "difficulty") || !cJSON_IsObject(mix) || cJSON_GetArraySize(mix) != 3)
            return 0;
        int64_t total = 0, n;
        for (int i = 0; i < 3; i++) {
            if (!valid_int(mix, levels[i], 0, count, &n))
                return 0;
            total += n;
        }
        if (total != count)
            return 0;
    }
    return 1;
}
// Only the server computes the effective count and approves a stored plan.
cJSON *prepare_selection(App *a, const char *type, cJSON *d) {
    if (eq(type, "QUESTION_POOL_STATS"))
        return pool_stats(a);
    cJSON *normalized = NULL;
    if (eq(type, "BLUEPRINT_PREVIEW")) {
        cJSON *err = blueprint_prepare(a, d, &normalized);
        return err ? err : ok(normalized);
    }
    if (!eq(type, "ROOM_CREATE") && !eq(type, "PRACTICE_START") && !eq(type, "HOMEWORK_CREATE"))
        return NULL;
    cJSON *sel = cJSON_GetObjectItemCaseSensitive(d, "selection");
    if (!sel)
        return NULL; // Legacy clients use the flat fields.
    if (cJSON_HasObjectItem(d, "topic_id") || cJSON_HasObjectItem(d, "topic_ids") ||
        cJSON_HasObjectItem(d, "difficulty") || cJSON_HasObjectItem(d, "difficulty_counts"))
        return fail(ERR_INVALID_INPUT);
    cJSON *err = blueprint_prepare(a, sel, &normalized);
    if (err)
        return err;
    int64_t count = jint(normalized, "question_count"), provided;
    if (cJSON_HasObjectItem(d, "question_count") &&
        (!valid_int(d, "question_count", 1, 100, &provided) || provided != count)) {
        cJSON_Delete(normalized);
        return fail(ERR_INVALID_INPUT);
    }
    if (!cJSON_HasObjectItem(d, "question_count"))
        num(d, "question_count", count);
    cJSON_ReplaceItemInObjectCaseSensitive(d, "selection", normalized);
    return NULL;
}

static const char SQL_UPSERT_SELECTION_RULES[] =
    "INSERT INTO selection_rules(assessment_id,rule_json) VALUES(?,?) ON CONFLICT(assessment_id) DO "
    "UPDATE SET rule_json=excluded.rule_json";

static int store_rule(App *a, int64_t id, cJSON *rules) {
    char *json = cJSON_PrintUnformatted(rules);
    if (!json)
        return 0;
    int rc = db_run(a, SQL_UPSERT_SELECTION_RULES, "is", I(id), json);
    free(json);
    return rc == SQLITE_OK;
}
int selection_save(App *a, int64_t id, cJSON *d) {
    cJSON *sel = cJSON_GetObjectItemCaseSensitive(d, "selection");
    if (sel)
        return store_rule(a, id, sel);
    cJSON *rules = object();
    const char *keys[] = {"topic_ids", "difficulty_counts"};
    for (int i = 0; i < 2; i++) {
        cJSON *v = cJSON_GetObjectItemCaseSensitive(d, keys[i]);
        if (v)
            cJSON_AddItemToObject(rules, keys[i], copy(v));
    }
    if (!rules->child) {
        cJSON_Delete(rules);
        return 1;
    }
    int saved = store_rule(a, id, rules);
    cJSON_Delete(rules);
    return saved;
}

static const char SQL_DRAW_LEGACY_QUESTIONS[] =
    "SELECT q.* FROM questions q JOIN topics p ON p.id=q.topic_id WHERE q.status='APPROVED' AND "
    "p.status='APPROVED' AND (?=0 OR q.topic_id=?) AND (?='' OR q.difficulty=?) AND (?=0 OR q.topic_id "
    "IN (SELECT value FROM json_each(?))) ORDER BY RANDOM() LIMIT ?";

cJSON *select_paper(App *a, cJSON *d, int64_t count, int64_t topic, const char *difficulty) {
    cJSON *ids = cJSON_GetObjectItemCaseSensitive(d, "topic_ids");
    cJSON *mix = cJSON_GetObjectItemCaseSensitive(d, "difficulty_counts");
    char *json = ids ? cJSON_PrintUnformatted(ids) : NULL;
    cJSON *paper = cJSON_CreateArray();
    if (ids && !json)
        return paper;
    for (int i = 0; i < (mix ? 3 : 1); i++) {
        const char *level = mix ? levels[i] : (difficulty ? difficulty : "");
        int64_t need = mix ? jint(mix, level) : count;
        if (!need)
            continue;
        cJSON *rows = db_all(a, SQL_DRAW_LEGACY_QUESTIONS, "iissisi", I(topic), I(topic), level, level,
                             I(ids != NULL), json ? json : "[]", I(need));
        while (rows && rows->child)
            cJSON_AddItemToArray(paper, cJSON_DetachItemFromArray(rows, 0));
        cJSON_Delete(rows);
    }
    free(json);
    return paper;
}

static const char SQL_SELECTION_RULES[] = "SELECT rule_json FROM selection_rules WHERE assessment_id=?";

static cJSON *read_rules(App *a, int64_t id) {
    cJSON *row = db_one(a, SQL_SELECTION_RULES, "i", I(id));
    cJSON *rules = row ? cJSON_Parse(jstr(row, "rule_json")) : object();
    cJSON_Delete(row);
    return rules;
}

static const AppError ERR_RULES_READ_FAILED = {CODE_INTERNAL_ERROR, "Cannot read selection rules"};

static cJSON *stored_paper(App *a, cJSON *s, cJSON **paper) {
    cJSON *rules = read_rules(a, jint(s, "id"));
    if (!rules)
        return fail(ERR_RULES_READ_FAILED);
    cJSON *err = NULL;
    if (cJSON_HasObjectItem(rules, "mode"))
        err = blueprint_draw(a, rules, paper);
    else
        *paper = select_paper(a, rules, jint(s, "question_count"), jint(s, "topic_id"),
                              jstr(s, "difficulty"));
    cJSON_Delete(rules);
    return err;
}

static const char SQL_SNAPSHOT_ITEM[] =
    "INSERT INTO "
    "attempt_items(attempt_id,question_id,position,prompt,choices_json,correct_choice,explanation,topic_"
    "id,difficulty) VALUES(?,?,?,?,?,?,?,?,?)";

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

static int64_t new_attempt(App *a, int64_t exam, int64_t user, int64_t ordinal, int64_t start,
                           int64_t deadline, cJSON *questions) {
    int rc = deadline
                 ? db_run(a, SQL_CREATE_TIMED_ATTEMPT, "iiiii", I(exam), I(user), I(ordinal), I(start),
                          I(deadline))
                 : db_run(a, SQL_CREATE_UNTIMED_ATTEMPT, "iiii", I(exam), I(user), I(ordinal), I(start));
    if (rc != SQLITE_OK)
        return 0;
    int64_t id = sqlite3_last_insert_rowid(a->db);
    return snapshot(a, id, questions) ? id : 0;
}

static cJSON *started(int64_t id, int64_t exam, int64_t deadline) {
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

static const AppError ERR_INSUFFICIENT_QUESTIONS = {CODE_INSUFFICIENT_QUESTIONS,
                                                    "Not enough approved questions"};
static const char SQL_CREATE_PRACTICE[] =
    "INSERT INTO "
    "assessments(mode,title,owner_id,question_count,duration_seconds,opens_at,quota,grade_policy,"
    "release_policy,topic_id,difficulty,privacy,status,created_at) "
    "VALUES('PRACTICE',?,?,?,NULLIF(?,0),?,1,'FIRST','IMMEDIATE',NULLIF(?,0),NULLIF(?,''),'PRIVATE','"
    "ONGOING',?)";
static const AppError ERR_PRACTICE_CREATE_FAILED = {CODE_INTERNAL_ERROR, "Could not create assessment"};
static const AppError ERR_ATTEMPT_CREATE_FAILED = {CODE_INTERNAL_ERROR, "Could not create attempt"};

static cJSON *practice_start(App *a, Client *c, cJSON *d) {
    int64_t count, duration = 0, topic;
    const char *difficulty;
    if (!valid_int(d, "question_count", 1, 100, &count) || !filters(d, &topic, &difficulty))
        return fail(ERR_INVALID_INPUT);
    cJSON *v = cJSON_GetObjectItemCaseSensitive(d, "duration_seconds");
    if (v && !cJSON_IsNull(v) && !valid_int(d, "duration_seconds", 1, 7200, &duration))
        return fail(ERR_INVALID_INPUT);
    const char *title = jstr(d, "title");
    if (cJSON_HasObjectItem(d, "title") && !text_ok(title, 1, 200))
        return fail(ERR_INVALID_INPUT);
    if (!selection_valid(a, d, count))
        return fail(ERR_INVALID_INPUT);
    cJSON *questions = NULL, *sel = cJSON_GetObjectItemCaseSensitive(d, "selection");
    if (sel) {
        cJSON *err = blueprint_draw(a, sel, &questions);
        if (err)
            return err;
    } else
        questions = select_paper(a, d, count, topic, difficulty);
    if (cJSON_GetArraySize(questions) != count) {
        cJSON_Delete(questions);
        return fail(ERR_INSUFFICIENT_QUESTIONS);
    }
    int64_t now = clock_now(c), deadline = duration ? now + duration : 0;
    int rc = db_run(a, SQL_CREATE_PRACTICE, "siiiiisi", *title ? title : "Practice", I(c->user_id),
                    I(count), I(duration), I(now), I(topic), difficulty ? difficulty : "", I(now));
    if (rc != SQLITE_OK) {
        cJSON_Delete(questions);
        return fail(ERR_PRACTICE_CREATE_FAILED);
    }
    int64_t exam = sqlite3_last_insert_rowid(a->db),
            id = new_attempt(a, exam, c->user_id, 1, now, deadline, questions);
    cJSON_Delete(questions);
    return id ? started(id, exam, deadline) : fail(ERR_ATTEMPT_CREATE_FAILED);
}

static const char SQL_ACTIVE_ATTEMPT[] =
    "SELECT id,deadline_at FROM attempts WHERE assessment_id=? AND user_id=? AND status='ACTIVE'";
static const AppError ERR_HOMEWORK_CLOSED = {CODE_CLOSED, "Outside the homework start window"};
static const char SQL_NEXT_ORDINAL[] =
    "SELECT COALESCE(MAX(ordinal),0) AS n FROM attempts WHERE assessment_id=? AND user_id=?";
static const AppError ERR_QUOTA_EXHAUSTED = {CODE_QUOTA_EXHAUSTED, "Attempt quota exhausted"};

static cJSON *homework_start(App *a, Client *c, cJSON *d) {
    int64_t exam;
    if (!valid_int(d, "assessment_id", 1, INT_MAX, &exam))
        return fail(ERR_INVALID_INPUT);
    if (!recipient(a, exam, c->user_id, 1))
        return fail(ERR_ACCESS_DENIED);
    cJSON *s = assessment(a, exam);
    if (!s || !eq(jstr(s, "mode"), "HOMEWORK")) {
        cJSON_Delete(s);
        return fail(ERR_ACCESS_DENIED);
    }
    cJSON *active = db_one(a, SQL_ACTIVE_ATTEMPT, "ii", I(exam), I(c->user_id));
    if (active) {
        cJSON *out = started(jint(active, "id"), exam, jint(active, "deadline_at"));
        cJSON_Delete(active);
        cJSON_Delete(s);
        return out;
    }
    int64_t now = clock_now(c);
    if (!eq(jstr(s, "status"), "PUBLISHED") || now < jint(s, "opens_at") || now >= jint(s, "due_at")) {
        cJSON_Delete(s);
        return fail(ERR_HOMEWORK_CLOSED);
    }
    cJSON *used = db_one(a, SQL_NEXT_ORDINAL, "ii", I(exam), I(c->user_id));
    int64_t ordinal = jint(used, "n") + 1;
    cJSON_Delete(used);
    if (ordinal > jint(s, "quota")) {
        cJSON_Delete(s);
        return fail(ERR_QUOTA_EXHAUSTED);
    }
    cJSON *questions = NULL, *err = stored_paper(a, s, &questions);
    if (err) {
        cJSON_Delete(s);
        return err;
    }
    if (cJSON_GetArraySize(questions) != jint(s, "question_count")) {
        cJSON_Delete(questions);
        cJSON_Delete(s);
        return fail(ERR_INSUFFICIENT_QUESTIONS);
    }
    int64_t deadline = now + jint(s, "duration_seconds");
    if (deadline > jint(s, "due_at"))
        deadline = jint(s, "due_at");
    int64_t id = new_attempt(a, exam, c->user_id, ordinal, now, deadline, questions);
    cJSON_Delete(questions);
    cJSON_Delete(s);
    return id ? started(id, exam, deadline) : fail(ERR_ATTEMPT_CREATE_FAILED);
}

static const char SQL_GENERATE_ROOM_CODE[] = "SELECT lower(hex(randomblob(6))) AS code";
static const char SQL_CREATE_ROOM[] =
    "INSERT INTO "
    "assessments(mode,title,owner_id,class_id,question_count,duration_seconds,opens_at,quota,grade_"
    "policy,release_policy,topic_id,difficulty,privacy,access_code,capacity,status,created_at) "
    "VALUES('ROOM',?,?,NULLIF(?,0),?,?,?,1,'FIRST','AFTER_CLOSE',NULLIF(?,0),NULLIF(?,''),?,?,?,'"
    "WAITING',?)";
static const AppError ERR_ROOM_CREATE_FAILED = {CODE_INTERNAL_ERROR, "Could not create room"};
static const AppError ERR_FILTER_SAVE_FAILED = {CODE_INTERNAL_ERROR, "Could not save filters"};

static cJSON *room_create(App *a, Client *c, cJSON *d) {
    int64_t count, duration, capacity, topic, cls = 0;
    const char *difficulty, *title = jstr(d, "title"), *privacy = jstr(d, "privacy"),
                            *code = jstr(d, "access_code");
    if (!text_ok(title, 1, 200) || !valid_int(d, "question_count", 1, 100, &count) ||
        !valid_int(d, "duration_seconds", 1, 7200, &duration) ||
        !valid_int(d, "capacity", 1, 100, &capacity) || !filters(d, &topic, &difficulty) ||
        (!eq(privacy, "PUBLIC") && !eq(privacy, "PRIVATE") && !eq(privacy, "RESTRICTED")))
        return fail(ERR_INVALID_INPUT);
    cJSON *v = cJSON_GetObjectItemCaseSensitive(d, "class_id");
    if (v && !cJSON_IsNull(v) && !valid_int(d, "class_id", 1, INT_MAX, &cls))
        return fail(ERR_INVALID_INPUT);
    if (cls) {
        if (!teacher(c) || !has(a, SQL_OWNS_CLASS, cls, c->user_id))
            return fail(ERR_ACCESS_DENIED);
    } else if (eq(privacy, "RESTRICTED"))
        return fail(ERR_INVALID_INPUT);
    if (cJSON_HasObjectItem(d, "access_code") && !text_ok(code, 1, 64))
        return fail(ERR_INVALID_INPUT);
    if (!selection_valid(a, d, count))
        return fail(ERR_INVALID_INPUT);
    if (!cJSON_HasObjectItem(d, "selection")) {
        cJSON *sample = select_paper(a, d, count, topic, difficulty);
        int available = cJSON_GetArraySize(sample);
        cJSON_Delete(sample);
        if (available != count)
            return fail(ERR_INSUFFICIENT_QUESTIONS);
    }
    cJSON *random = db_one(a, SQL_GENERATE_ROOM_CODE, "");
    const char *selected = *code ? code : jstr(random, "code");
    int rc = db_run(a, SQL_CREATE_ROOM, "siiiiiisssii", title, I(c->user_id), I(cls), I(count),
                    I(duration), I(clock_now(c)), I(topic), difficulty ? difficulty : "", privacy,
                    selected, I(capacity), I(clock_now(c)));
    cJSON *out = object();
    int64_t id = sqlite3_last_insert_rowid(a->db);
    num(out, "id", id);
    num(out, "assessment_id", id);
    cJSON_AddStringToObject(out, "access_code", selected);
    cJSON_Delete(random);
    if (rc != SQLITE_OK) {
        cJSON_Delete(out);
        return fail(ERR_ROOM_CREATE_FAILED);
    }
    if (!selection_save(a, id, d)) {
        cJSON_Delete(out);
        return fail(ERR_FILTER_SAVE_FAILED);
    }
    audit_log(a, c->user_id, "ROOM_CREATE", id, privacy);
    return ok(out);
}

static int room_allowed(App *a, Client *c, cJSON *s) {
    int64_t cls = jint(s, "class_id");
    return !cls || jint(s, "owner_id") == c->user_id || class_member(a, cls, c->user_id);
}

static const AppError ERR_ROOM_CLOSED = {CODE_ROOM_CLOSED, "Room roster is closed"};
static const char SQL_ROOM_SIZE[] = "SELECT COUNT(*) AS n FROM room_members WHERE assessment_id=?";
static const AppError ERR_ROOM_FULL = {CODE_ROOM_FULL, "Room is full"};
static const char SQL_JOIN_ROOM[] =
    "INSERT INTO room_members(assessment_id,user_id,joined_at) VALUES(?,?,?)";
static const AppError ERR_ROOM_JOIN_FAILED = {CODE_INTERNAL_ERROR, "Could not join room"};

static cJSON *room_join(App *a, Client *c, cJSON *d, cJSON *s) {
    int64_t id = jint(s, "id");
    if (!room_allowed(a, c, s))
        return fail(ERR_ACCESS_DENIED);
    if (member(a, id, c->user_id)) {
        cJSON *out = object();
        num(out, "assessment_id", id);
        cJSON_AddBoolToObject(out, "joined", 1);
        return ok(out);
    }
    if (!eq(jstr(s, "status"), "WAITING"))
        return fail(ERR_ROOM_CLOSED);
    if (eq(jstr(s, "privacy"), "PRIVATE") && !eq(jstr(d, "access_code"), jstr(s, "access_code")))
        return fail(ERR_ACCESS_DENIED);
    cJSON *n = db_one(a, SQL_ROOM_SIZE, "i", I(id));
    int full = jint(n, "n") >= jint(s, "capacity");
    cJSON_Delete(n);
    if (full)
        return fail(ERR_ROOM_FULL);
    if (db_run(a, SQL_JOIN_ROOM, "iii", I(id), I(c->user_id), I(clock_now(c))) != SQLITE_OK)
        return fail(ERR_ROOM_JOIN_FAILED);
    audit_log(a, c->user_id, "ROOM_JOIN", id, "JOINED");
    cJSON *count = db_one(a, SQL_ROOM_SIZE, "i", I(id));
    cJSON *listeners = db_all(a, SQL_ROOM_AUDIENCE, "ii", I(id), I(id)), *listener;
    cJSON_ArrayForEach(listener, listeners) {
        cJSON *event = object();
        num(event, "assessment_id", id);
        num(event, "member_count", jint(count, "n"));
        notify_user(a, jint(listener, "user_id"), "ROOM_MEMBER_JOINED", event);
    }
    cJSON_Delete(count);
    cJSON_Delete(listeners);
    cJSON *out = object();
    num(out, "assessment_id", id);
    cJSON_AddBoolToObject(out, "joined", 1);
    return ok(out);
}

static const AppError ERR_ROOM_NOT_WAITING = {CODE_INVALID_STATE, "Room is no longer waiting"};
static const char SQL_ORDERED_ROSTER[] =
    "SELECT user_id FROM room_members WHERE assessment_id=? ORDER BY user_id";
static const AppError ERR_EMPTY_ROOM = {CODE_EMPTY_ROOM, "At least one participant is required"};
static const AppError ERR_INELIGIBLE_STUDENT = {
    CODE_INELIGIBLE_MEMBER,
    "A joined account is no longer an active Student; rebuild the eligible roster before starting"};
static const AppError ERR_INELIGIBLE_CLASS_MEMBER = {CODE_INELIGIBLE_MEMBER,
                                                     "Participant no longer belongs to the class"};
static const char SQL_START_ROOM[] =
    "UPDATE assessments SET status='ONGOING',started_at=?,deadline_at=? WHERE id=?";

static cJSON *room_start(App *a, Client *c, cJSON *s) {
    int64_t id = jint(s, "id");
    if (jint(s, "owner_id") != c->user_id)
        return fail(ERR_ACCESS_DENIED);
    if (!eq(jstr(s, "status"), "WAITING"))
        return fail(ERR_ROOM_NOT_WAITING);
    cJSON *roster = db_all(a, SQL_ORDERED_ROSTER, "i", I(id));
    if (!cJSON_GetArraySize(roster)) {
        cJSON_Delete(roster);
        return fail(ERR_EMPTY_ROOM);
    }
    cJSON *r;
    cJSON_ArrayForEach(r, roster) {
        cJSON *eligible = db_one(a, SQL_ACTIVE_STUDENT, "i", I(jint(r, "user_id")));
        if (!eligible) {
            cJSON_Delete(roster);
            return fail(ERR_INELIGIBLE_STUDENT);
        }
        cJSON_Delete(eligible);
        if (jint(s, "class_id") && jint(r, "user_id") != jint(s, "owner_id") &&
            !class_member(a, jint(s, "class_id"), jint(r, "user_id"))) {
            cJSON_Delete(roster);
            return fail(ERR_INELIGIBLE_CLASS_MEMBER);
        }
    }
    // Rút đề một lần trước vòng lặp để cả phòng nhận cùng thứ tự câu.
    cJSON *questions = NULL, *err = stored_paper(a, s, &questions);
    if (err) {
        cJSON_Delete(roster);
        return err;
    }
    if (cJSON_GetArraySize(questions) != jint(s, "question_count")) {
        cJSON_Delete(questions);
        cJSON_Delete(roster);
        return fail(ERR_INSUFFICIENT_QUESTIONS);
    }
    int64_t now = clock_now(c), deadline = now + jint(s, "duration_seconds");
    db_run(a, SQL_START_ROOM, "iii", I(now), I(deadline), I(id));
    cJSON_ArrayForEach(r, roster) {
        int64_t attempt_id = new_attempt(a, id, jint(r, "user_id"), 1, now, deadline, questions);
        if (!attempt_id) {
            cJSON_Delete(questions);
            cJSON_Delete(roster);
            return fail(ERR_ATTEMPT_CREATE_FAILED);
        }
        cJSON *event = object();
        num(event, "assessment_id", id);
        num(event, "attempt_id", attempt_id);
        num(event, "deadline_at", deadline);
        notify_user(a, jint(r, "user_id"), "ROOM_STARTED", event);
    }
    audit_log(a, c->user_id, "ROOM_START", id, "ONGOING");
    cJSON_Delete(questions);
    cJSON_Delete(roster);
    cJSON *out = object();
    num(out, "assessment_id", id);
    num(out, "deadline_at", deadline);
    return ok(out);
}

static const AppError ERR_ROOM_NOT_STARTED = {CODE_INVALID_STATE, "Room has not started"};
static const char SQL_ACTIVE_ROOM_ATTEMPTS[] =
    "SELECT id FROM attempts WHERE assessment_id=? AND status='ACTIVE'";
static const char SQL_END_ROOM[] = "UPDATE assessments SET status='FINISHED',deadline_at=? WHERE id=?";
static const char SQL_ROOM_MEMBERS[] = "SELECT user_id FROM room_members WHERE assessment_id=?";

static cJSON *room_end(App *a, Client *c, cJSON *s) {
    int64_t id = jint(s, "id");
    if (jint(s, "owner_id") != c->user_id)
        return fail(ERR_ACCESS_DENIED);
    if (eq(jstr(s, "status"), "FINISHED")) {
        cJSON *out = object();
        num(out, "assessment_id", id);
        return ok(out);
    }
    if (!eq(jstr(s, "status"), "ONGOING"))
        return fail(ERR_ROOM_NOT_STARTED);
    cJSON *rows = db_all(a, SQL_ACTIVE_ROOM_ATTEMPTS, "i", I(id)), *r;
    cJSON_ArrayForEach(r, rows) finalize(a, jint(r, "id"), "OWNER_ENDED", clock_now(c));
    cJSON_Delete(rows);
    db_run(a, SQL_END_ROOM, "ii", I(clock_now(c)), I(id));
    audit_log(a, c->user_id, "ROOM_END", id, "OWNER_ENDED");
    room_finished(a, id);
    rows = db_all(a, SQL_ROOM_MEMBERS, "i", I(id));
    cJSON_ArrayForEach(r, rows) {
        cJSON *event = object();
        num(event, "assessment_id", id);
        notify_user(a, jint(r, "user_id"), "ROOM_ENDED", event);
    }
    cJSON_Delete(rows);
    cJSON *out = object();
    num(out, "assessment_id", id);
    return ok(out);
}

static const AppError ERR_BLUEPRINT_LOCKED = {CODE_INVALID_STATE,
                                              "Only waiting rooms can change their blueprint"};
static const char SQL_UPDATE_ROOM_BLUEPRINT[] =
    "UPDATE assessments SET question_count=?,topic_id=NULL,difficulty=NULL WHERE id=?";
static const AppError ERR_BLUEPRINT_UPDATE_FAILED = {CODE_INTERNAL_ERROR, "Unable to update room"};

static cJSON *update_blueprint(App *a, Client *c, cJSON *s, cJSON *d) {
    int64_t id = jint(s, "id");
    if (jint(s, "owner_id") != c->user_id)
        return fail(ERR_ACCESS_DENIED);
    if (!eq(jstr(s, "status"), "WAITING"))
        return fail(ERR_BLUEPRINT_LOCKED);
    cJSON *plan = NULL;
    cJSON *err = blueprint_prepare(a, cJSON_GetObjectItemCaseSensitive(d, "selection"), &plan);
    if (err)
        return err;
    if (!store_rule(a, id, plan) || db_run(a, SQL_UPDATE_ROOM_BLUEPRINT, "ii",
                                           I(jint(plan, "question_count")), I(id)) != SQLITE_OK) {
        cJSON_Delete(plan);
        return fail(ERR_BLUEPRINT_UPDATE_FAILED);
    }
    audit_log(a, c->user_id, "ROOM_UPDATE_BLUEPRINT", id, jstr(plan, "mode"));
    cJSON *out = object();
    num(out, "assessment_id", id);
    num(out, "question_count", jint(plan, "question_count"));
    cJSON_AddItemToObject(out, "selection", plan);
    return ok(out);
}

static const char SQL_ROOM_ROSTER[] =
    "SELECT m.user_id,u.username,m.joined_at FROM room_members m JOIN users u ON u.id=m.user_id WHERE "
    "m.assessment_id=? ORDER BY m.joined_at,m.user_id";
static const char SQL_PARTICIPANT_ATTEMPT[] =
    "SELECT id FROM attempts WHERE assessment_id=? AND user_id=?";

static cJSON *room_detail(App *a, Client *c, cJSON *s) {
    int64_t id = jint(s, "id");
    int owner = jint(s, "owner_id") == c->user_id, joined = member(a, id, c->user_id);
    if (teacher(c) && !owner)
        return fail(ERR_ACCESS_DENIED);
    if (!owner && !joined && (!eq(jstr(s, "privacy"), "PUBLIC") || !room_allowed(a, c, s)))
        return fail(ERR_ACCESS_DENIED);
    cJSON *out = object();
    cJSON *room = copy(s);
    if (!owner)
        cJSON_DeleteItemFromObject(room, "access_code");
    cJSON_AddItemToObject(out, "room", room);
    cJSON *plan = read_rules(a, id);
    if (plan && plan->child)
        cJSON_AddItemToObject(out, "selection", plan);
    else
        cJSON_Delete(plan);
    cJSON_AddStringToObject(out, "status", jstr(s, "status"));
    num(out, "assessment_id", id);
    if (owner || joined)
        cJSON_AddItemToObject(out, "members", db_all(a, SQL_ROOM_ROSTER, "i", I(id)));
    cJSON *t = db_one(a, SQL_PARTICIPANT_ATTEMPT, "ii", I(id), I(c->user_id));
    if (t)
        num(out, "own_attempt_id", jint(t, "id"));
    else
        cJSON_AddNullToObject(out, "own_attempt_id");
    cJSON_Delete(t);
    return ok(out);
}

static const char SQL_ROOM_RESULTS[] = "SELECT t.*,u.username FROM attempts t JOIN users u ON "
                                       "u.id=t.user_id WHERE t.assessment_id=? ORDER BY t.user_id";

static cJSON *room_results(App *a, Client *c, cJSON *s) {
    int64_t id = jint(s, "id");
    if (jint(s, "owner_id") != c->user_id)
        return fail(ERR_ACCESS_DENIED);
    cJSON *rows = db_all(a, SQL_ROOM_RESULTS, "i", I(id)), *r;
    if (!teacher(c) && !eq(jstr(s, "status"), "FINISHED"))
        cJSON_ArrayForEach(r, rows) hide_score(r);
    return items(rows);
}

static int valid_choice(cJSON *value) {
    return value &&
           (cJSON_IsNull(value) ||
            (cJSON_IsString(value) && (eq(value->valuestring, "A") || eq(value->valuestring, "B") ||
                                       eq(value->valuestring, "C") || eq(value->valuestring, "D"))));
}

static const char SQL_IS_ATTEMPT_ITEM[] =
    "SELECT 1 FROM attempt_items WHERE attempt_id=? AND question_id=?";

static int own_item(App *a, int64_t attempt_id, int64_t question_id) {
    return has(a, SQL_IS_ATTEMPT_ITEM, attempt_id, question_id);
}

static const char SQL_CLEAR_ANSWER[] = "DELETE FROM answers WHERE attempt_id=? AND question_id=?";
static const char SQL_UPSERT_ANSWER[] = "INSERT INTO answers(attempt_id,question_id,choice,updated_at) "
                                        "VALUES(?,?,?,?) ON CONFLICT(attempt_id,question_id) DO UPDATE "
                                        "SET choice=excluded.choice,updated_at=excluded.updated_at";

static int save_answer(App *a, int64_t id, int64_t q, cJSON *value, int64_t now) {
    if (cJSON_IsNull(value))
        return db_run(a, SQL_CLEAR_ANSWER, "ii", I(id), I(q));
    return db_run(a, SQL_UPSERT_ANSWER, "iisi", I(id), I(q), value->valuestring, I(now));
}

static int parse_question_id(const char *text, int64_t *out) {
    if (!text || !*text)
        return 0;
    if (text[0] == '0')
        return 0;
    for (const char *p = text; *p; p++)
        if (*p < '0' || *p > '9')
            return 0;
    char *end;
    long long id = strtoll(text, &end, 10);
    if (*end || id <= 0 || id > INT_MAX)
        return 0;
    *out = id;
    return 1;
}

static const AppError ERR_ATTEMPT_CLOSED = {CODE_ATTEMPT_CLOSED, "Attempt is closed"};
static const AppError ERR_PRACTICE_NOT_ABANDONABLE = {CODE_INVALID_STATE,
                                                      "Only untimed practice can be abandoned"};
static const char SQL_ABANDON_ATTEMPT[] =
    "UPDATE attempts SET status='ABANDONED',end_reason='ABANDONED',finalized_at=? WHERE id=? AND "
    "status='ACTIVE'";
static const char SQL_END_PRACTICE[] =
    "UPDATE assessments SET status='FINISHED' WHERE id=(SELECT assessment_id FROM attempts WHERE id=?)";
static const AppError ERR_ANSWER_SAVE_FAILED = {CODE_INTERNAL_ERROR, "Could not save answer"};
static const char SQL_CLEAR_ATTEMPT_ANSWERS[] = "DELETE FROM answers WHERE attempt_id=?";

static cJSON *attempt_write(App *a, Client *c, cJSON *d, const char *type) {
    int64_t id;
    if (!valid_int(d, "attempt_id", 1, INT_MAX, &id))
        return fail(ERR_INVALID_INPUT);
    cJSON *t = attempt(a, id);
    if (!t)
        return fail(ERR_ATTEMPT_NOT_FOUND);
    if (!owns_attempt(c, t)) {
        cJSON_Delete(t);
        return fail(ERR_ACCESS_DENIED);
    }
    if (eq(type, "ATTEMPT_SUBMIT") && eq(jstr(t, "status"), "FINALIZED")) {
        cJSON_Delete(t);
        return result(a, c, id, 0);
    }
    if (!eq(jstr(t, "status"), "ACTIVE") ||
        (jint(t, "deadline_at") && clock_now(c) >= jint(t, "deadline_at"))) {
        cJSON_Delete(t);
        return fail(ERR_ATTEMPT_CLOSED);
    }
    if (eq(type, "PRACTICE_ABANDON")) {
        if (!eq(jstr(t, "mode"), "PRACTICE") || jint(t, "deadline_at")) {
            cJSON_Delete(t);
            return fail(ERR_PRACTICE_NOT_ABANDONABLE);
        }
        db_run(a, SQL_ABANDON_ATTEMPT, "ii", I(clock_now(c)), I(id));
        db_run(a, SQL_END_PRACTICE, "i", I(id));
        cJSON_Delete(t);
        return result(a, c, id, 0);
    }
    cJSON_Delete(t);
    if (eq(type, "ANSWER_SET")) {
        int64_t q;
        cJSON *choice = cJSON_GetObjectItemCaseSensitive(d, "choice");
        if (!valid_int(d, "question_id", 1, INT_MAX, &q) || !valid_choice(choice) || !own_item(a, id, q))
            return fail(ERR_INVALID_INPUT);
        if (save_answer(a, id, q, choice, clock_now(c)) != SQLITE_OK)
            return fail(ERR_ANSWER_SAVE_FAILED);
        cJSON *out = object();
        num(out, "attempt_id", id);
        num(out, "question_id", q);
        cJSON_AddItemToObject(out, "choice", copy(choice));
        return ok(out);
    }
    cJSON *answers = cJSON_GetObjectItemCaseSensitive(d, "answers");
    if (answers && !cJSON_IsObject(answers))
        return fail(ERR_INVALID_INPUT);
    cJSON *v;
    cJSON_ArrayForEach(v, answers) {
        int64_t q;
        if (!parse_question_id(v->string, &q) || !valid_choice(v) || !own_item(a, id, q))
            return fail(ERR_INVALID_INPUT);
        for (cJSON *earlier = answers->child; earlier != v; earlier = earlier->next)
            if (eq(earlier->string, v->string))
                return fail(ERR_INVALID_INPUT);
    }
    if (answers) {
        db_run(a, SQL_CLEAR_ATTEMPT_ANSWERS, "i", I(id));
        cJSON_ArrayForEach(v, answers) {
            int64_t q;
            parse_question_id(v->string, &q);
            if (save_answer(a, id, q, v, clock_now(c)) != SQLITE_OK)
                return fail(ERR_ANSWER_SAVE_FAILED);
        }
    }
    finalize(a, id, "MANUAL", clock_now(c));
    return result(a, c, id, 0);
}

static const char SQL_TEACHER_HISTORY[] =
    "SELECT t.id FROM attempts t JOIN assessments s ON s.id=t.assessment_id WHERE s.owner_id=? AND "
    "s.mode IN('HOMEWORK','ROOM') ORDER BY t.started_at DESC,t.id DESC";
static const char SQL_STUDENT_HISTORY[] =
    "SELECT id FROM attempts WHERE user_id=? ORDER BY started_at DESC,id DESC";

static cJSON *history(App *a, Client *c) {
    const char *sql = teacher(c) ? SQL_TEACHER_HISTORY : SQL_STUDENT_HISTORY;
    cJSON *rows = db_all(a, sql, "i", I(c->user_id)), *r, *out = cJSON_CreateArray();
    cJSON_ArrayForEach(r, rows) {
        cJSON *t = attempt(a, jint(r, "id"));
        if (!reads_attempt(a, c, t)) {
            cJSON_Delete(t);
            continue;
        }
        int score, feedback;
        visibility(c, t, clock_now(c), &score, &feedback);
        if (!score)
            hide_score(t);
        num(t, "attempt_id", jint(t, "id"));
        cJSON_AddBoolToObject(t, "score_visible", score);
        cJSON_AddBoolToObject(t, "feedback_visible", feedback);
        cJSON_AddItemToArray(out, t);
    }
    cJSON_Delete(rows);
    return items(out);
}

static const char SQL_TEACHER_FINALIZED_ATTEMPTS[] =
    "SELECT t.id FROM attempts t JOIN assessments s ON s.id=t.assessment_id WHERE t.status='FINALIZED' "
    "AND s.owner_id=? AND s.mode IN('HOMEWORK','ROOM') ORDER BY t.finalized_at DESC,t.id DESC";
static const char SQL_STUDENT_FINALIZED_ATTEMPTS[] =
    "SELECT id FROM attempts WHERE status='FINALIZED' AND user_id=? ORDER BY finalized_at DESC,id DESC";
static const char SQL_LATEST_GRADE[] = "SELECT id FROM attempts WHERE assessment_id=? AND user_id=? AND "
                                       "status='FINALIZED' ORDER BY ordinal DESC LIMIT 1";
static const char SQL_BEST_GRADE[] = "SELECT id FROM attempts WHERE assessment_id=? AND user_id=? AND "
                                     "status='FINALIZED' ORDER BY score DESC,ordinal ASC LIMIT 1";
static const char SQL_FIRST_GRADE[] = "SELECT id FROM attempts WHERE assessment_id=? AND user_id=? AND "
                                      "status='FINALIZED' ORDER BY ordinal ASC LIMIT 1";
static const char SQL_TOPIC_ACCURACY[] =
    "SELECT q.topic_id,p.name,COUNT(*) AS valid_count,SUM(CASE WHEN r.choice=q.correct_choice THEN 1 "
    "ELSE 0 END) AS correct_count FROM attempt_items q LEFT JOIN answers r ON r.attempt_id=q.attempt_id "
    "AND r.question_id=q.question_id LEFT JOIN topics p ON p.id=q.topic_id WHERE q.attempt_id=? GROUP "
    "BY q.topic_id,p.name";

static cJSON *statistics(App *a, Client *c) {
    const char *sql = teacher(c) ? SQL_TEACHER_FINALIZED_ATTEMPTS : SQL_STUDENT_FINALIZED_ATTEMPTS;
    cJSON *rows = db_all(a, sql, "i", I(c->user_id));
    cJSON *r, *recent = cJSON_CreateArray(), *topics = cJSON_CreateArray();
    int64_t count = 0, grade_count = 0, correct = 0, valid = 0, homework = 0;
    double sum = 0, high = 0;
    cJSON *seen = object();
    cJSON_ArrayForEach(r, rows) {
        cJSON *t = attempt(a, jint(r, "id"));
        if (!reads_attempt(a, c, t)) {
            cJSON_Delete(t);
            continue;
        }
        count++;
        int representative = 1;
        if (eq(jstr(t, "mode"), "HOMEWORK")) {
            char key[80];
            snprintf(key, sizeof(key), "%lld:%lld", (long long)jint(t, "assessment_id"),
                     (long long)jint(t, "user_id"));
            if (!cJSON_HasObjectItem(seen, key)) {
                cJSON_AddTrueToObject(seen, key);
                homework++;
            }
            const char *sql = eq(jstr(t, "grade_policy"), "LATEST") ? SQL_LATEST_GRADE
                              : eq(jstr(t, "grade_policy"), "BEST") ? SQL_BEST_GRADE
                                                                    : SQL_FIRST_GRADE;
            cJSON *chosen = db_one(a, sql, "ii", I(jint(t, "assessment_id")), I(jint(t, "user_id")));
            representative = jint(chosen, "id") == jint(t, "id");
            cJSON_Delete(chosen);
        }
        int score, feedback;
        visibility(c, t, clock_now(c), &score, &feedback);
        if (score) {
            double value = cJSON_GetNumberValue(cJSON_GetObjectItemCaseSensitive(t, "score"));
            if (representative) {
                grade_count++;
                sum += value;
                if (value > high)
                    high = value;
            }
            if (feedback && representative) {
                correct += jint(t, "correct_count");
                valid += jint(t, "valid_count");
            }
            if (cJSON_GetArraySize(recent) < 20) {
                cJSON *entry = object();
                num(entry, "id", jint(t, "id"));
                cJSON_AddNumberToObject(entry, "score", value);
                num(entry, "finalized_at", jint(t, "finalized_at"));
                cJSON_AddStringToObject(entry, "mode", jstr(t, "mode"));
                cJSON_AddItemToArray(recent, entry);
            }
        }
        if (feedback && representative) {
            cJSON *parts = db_all(a, SQL_TOPIC_ACCURACY, "i", I(jint(t, "id"))), *part;
            cJSON_ArrayForEach(part, parts) {
                cJSON *target = NULL, *existing;
                cJSON_ArrayForEach(existing,
                                   topics) if (jint(existing, "topic_id") == jint(part, "topic_id")) {
                    target = existing;
                    break;
                }
                if (!target) {
                    target = copy(part);
                    cJSON_AddItemToArray(topics, target);
                } else {
                    int64_t n = jint(target, "valid_count") + jint(part, "valid_count"),
                            k = jint(target, "correct_count") + jint(part, "correct_count");
                    cJSON_ReplaceItemInObject(target, "valid_count", cJSON_CreateNumber((double)n));
                    cJSON_ReplaceItemInObject(target, "correct_count", cJSON_CreateNumber((double)k));
                }
            }
            cJSON_Delete(parts);
        }
        cJSON_Delete(t);
    }
    cJSON_ArrayForEach(r, topics) cJSON_AddNumberToObject(
        r, "accuracy",
        jint(r, "valid_count") ? 100.0 * jint(r, "correct_count") / jint(r, "valid_count") : 0);
    cJSON_Delete(rows);
    cJSON_Delete(seen);
    cJSON *out = object();
    num(out, "completed_attempts", count);
    num(out, "completed_homework", homework);
    if (grade_count) {
        cJSON_AddNumberToObject(out, "average_score", sum / grade_count);
        cJSON_AddNumberToObject(out, "highest_score", high);
    } else {
        cJSON_AddNullToObject(out, "average_score");
        cJSON_AddNullToObject(out, "highest_score");
    }
    if (valid)
        cJSON_AddNumberToObject(out, "accuracy", 100.0 * correct / valid);
    else
        cJSON_AddNullToObject(out, "accuracy");
    cJSON_AddItemToObject(out, "by_topic", topics);
    cJSON_AddItemToObject(out, "recent", recent);
    return ok(out);
}

static const char SQL_TEACHER_ROOMS[] =
    "SELECT s.id,s.id AS "
    "assessment_id,s.title,s.owner_id,s.class_id,s.question_count,s.duration_seconds,s.privacy,s."
    "capacity,s.status,s.started_at,s.deadline_at,(SELECT COUNT(*) FROM room_members m WHERE "
    "m.assessment_id=s.id) AS member_count FROM assessments s WHERE s.mode='ROOM' AND s.owner_id=? AND "
    "(s.class_id IS NULL OR EXISTS(SELECT 1 FROM classes cl WHERE cl.id=s.class_id AND "
    "cl.owner_id=s.owner_id)) ORDER BY s.id DESC";
static const char SQL_STUDENT_ROOMS[] =
    "SELECT s.id,s.id AS "
    "assessment_id,s.title,s.owner_id,s.class_id,s.question_count,s.duration_seconds,s.privacy,s."
    "capacity,s.status,s.started_at,s.deadline_at,(SELECT COUNT(*) FROM room_members m WHERE "
    "m.assessment_id=s.id) AS member_count FROM assessments s WHERE s.mode='ROOM' AND ((s.owner_id=? "
    "AND (s.class_id IS NULL OR (?=1 AND EXISTS(SELECT 1 FROM classes c WHERE c.id=s.class_id AND "
    "c.owner_id=s.owner_id)))) OR EXISTS(SELECT 1 FROM room_members m WHERE m.assessment_id=s.id AND "
    "m.user_id=?) OR (s.privacy='PUBLIC' AND s.status='WAITING' AND (s.class_id IS NULL OR "
    "EXISTS(SELECT 1 FROM class_members m WHERE m.class_id=s.class_id AND m.user_id=? AND "
    "m.status='ACTIVE')))) ORDER BY s.id DESC";
static const AppError ERR_ROOM_NOT_FOUND = {CODE_NOT_FOUND, "Room not found"};

cJSON *handle_exam(App *a, Client *c, const char *type, cJSON *d) {
    if (eq(type, "PRACTICE_START"))
        return practice_start(a, c, d);
    if (eq(type, "HOMEWORK_START"))
        return homework_start(a, c, d);
    if (eq(type, "ROOM_CREATE"))
        return room_create(a, c, d);
    if (eq(type, "HISTORY"))
        return history(a, c);
    if (eq(type, "STATISTICS"))
        return statistics(a, c);
    if (eq(type, "ANSWER_SET") || eq(type, "ATTEMPT_SUBMIT") || eq(type, "PRACTICE_ABANDON"))
        return attempt_write(a, c, d, type);
    if (eq(type, "ATTEMPT_GET") || eq(type, "ATTEMPT_RESULT")) {
        int64_t id;
        if (!valid_int(d, "attempt_id", 1, INT_MAX, &id))
            return fail(ERR_INVALID_INPUT);
        return result(a, c, id, eq(type, "ATTEMPT_GET"));
    }
    if (eq(type, "ROOM_LIST")) {
        if (teacher(c))
            return items(db_all(a, SQL_TEACHER_ROOMS, "i", I(c->user_id)));
        return items(db_all(a, SQL_STUDENT_ROOMS, "iiii", I(c->user_id), I(teacher(c)), I(c->user_id),
                            I(c->user_id)));
    }
    if (eq(type, "ROOM_UPDATE_BLUEPRINT") || eq(type, "ROOM_JOIN") || eq(type, "ROOM_START") ||
        eq(type, "ROOM_END") || eq(type, "ROOM_DETAIL") || eq(type, "ROOM_RESULTS")) {
        int64_t id;
        if (!valid_int(d, "assessment_id", 1, INT_MAX, &id))
            return fail(ERR_INVALID_INPUT);
        cJSON *s = assessment(a, id);
        if (!s || !eq(jstr(s, "mode"), "ROOM")) {
            cJSON_Delete(s);
            return fail(ERR_ROOM_NOT_FOUND);
        }
        if (jint(s, "class_id") && jint(s, "owner_id") == c->user_id &&
            (!teacher(c) || !has(a, SQL_OWNS_CLASS, jint(s, "class_id"), c->user_id))) {
            cJSON_Delete(s);
            return fail(ERR_ACCESS_DENIED);
        }
        cJSON *out;
        if (eq(type, "ROOM_UPDATE_BLUEPRINT"))
            out = update_blueprint(a, c, s, d);
        else if (eq(type, "ROOM_JOIN"))
            out = room_join(a, c, d, s);
        else if (eq(type, "ROOM_START"))
            out = room_start(a, c, s);
        else if (eq(type, "ROOM_END"))
            out = room_end(a, c, s);
        else if (eq(type, "ROOM_RESULTS"))
            out = room_results(a, c, s);
        else
            out = room_detail(a, c, s);
        cJSON_Delete(s);
        return out;
    }
    return NULL;
}
