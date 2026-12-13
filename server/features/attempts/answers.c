#include "handlers.h"

static int valid_choice(cJSON *value) {
    return value &&
           (cJSON_IsNull(value) ||
            (cJSON_IsString(value) && (eq(value->valuestring, "A") || eq(value->valuestring, "B") ||
                                       eq(value->valuestring, "C") || eq(value->valuestring, "D"))));
}

static const char SQL_IS_ATTEMPT_ITEM[] =
    "SELECT 1 FROM attempt_items WHERE attempt_id=? AND question_id=?";

static int own_item(App *a, int64_t attempt_id, int64_t question_id) {
    return row_exists(a, SQL_IS_ATTEMPT_ITEM, attempt_id, question_id);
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

cJSON *attempt_write(App *a, Client *c, cJSON *d, const char *type) {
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
    // Có thể lần trước đã nộp thành công nhưng client mất phản hồi. Trả lại điểm theo quyền hiện tại.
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
    // Không gửi answers thì giữ dữ liệu đã lưu. Gửi {} nghĩa là nộp bài trắng.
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
