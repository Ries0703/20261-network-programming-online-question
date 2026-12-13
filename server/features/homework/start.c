#include "handlers.h"

static const char SQL_ACTIVE_ATTEMPT[] =
    "SELECT id,deadline_at FROM attempts WHERE assessment_id=? AND user_id=? AND status='ACTIVE'";
static const AppError ERR_HOMEWORK_CLOSED = {CODE_CLOSED, "Outside the homework start window"};
static const char SQL_NEXT_ORDINAL[] =
    "SELECT COALESCE(MAX(ordinal),0) AS n FROM attempts WHERE assessment_id=? AND user_id=?";
static const AppError ERR_QUOTA_EXHAUSTED = {CODE_QUOTA_EXHAUSTED, "Attempt quota exhausted"};

cJSON *homework_start(App *a, Client *c, cJSON *d) {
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
    // Mở lại bài đang làm trước khi xét quota để không trừ thêm một lượt.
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
