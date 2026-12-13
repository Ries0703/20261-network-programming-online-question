#include "handlers.h"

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

void hide_score(cJSON *t) {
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

const AppError ERR_ATTEMPT_NOT_FOUND = {CODE_NOT_FOUND, "Attempt not found"};
static const AppError ERR_RESULT_NOT_READY = {CODE_RESULT_NOT_READY,
                                              "The learner has not finalized this attempt"};
static const char SQL_SAVED_ANSWERS[] =
    "SELECT question_id,choice FROM answers WHERE attempt_id=? ORDER BY question_id";

cJSON *result(App *a, Client *c, int64_t id, int include_paper) {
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

static const char SQL_TEACHER_HISTORY[] =
    "SELECT t.id FROM attempts t JOIN assessments s ON s.id=t.assessment_id WHERE s.owner_id=? AND "
    "s.mode IN('HOMEWORK','ROOM') ORDER BY t.started_at DESC,t.id DESC";
static const char SQL_STUDENT_HISTORY[] =
    "SELECT id FROM attempts WHERE user_id=? ORDER BY started_at DESC,id DESC";

cJSON *history(App *a, Client *c) {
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
    return list_response(out);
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

cJSON *statistics(App *a, Client *c) {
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
        // Một bài tập có thể làm nhiều lần nhưng chỉ một lượt được tính vào điểm trung bình.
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
