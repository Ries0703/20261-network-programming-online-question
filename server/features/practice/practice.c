#include "handlers.h"

static const char SQL_CREATE_PRACTICE[] =
    "INSERT INTO "
    "assessments(mode,title,owner_id,question_count,duration_seconds,opens_at,quota,grade_policy,"
    "release_policy,topic_id,difficulty,privacy,status,created_at) "
    "VALUES('PRACTICE',?,?,?,NULLIF(?,0),?,1,'FIRST','IMMEDIATE',NULLIF(?,0),NULLIF(?,''),'PRIVATE','"
    "ONGOING',?)";
static const AppError ERR_PRACTICE_CREATE_FAILED = {CODE_INTERNAL_ERROR, "Could not create assessment"};

cJSON *practice_start(App *a, Client *c, cJSON *d) {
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
