#include "assessment.h"

int eq(const char *a, const char *b) {
    return a && b && !strcmp(a, b);
}

int64_t clock_now(Client *c) {
    return c->received_at ? c->received_at : (int64_t)time(NULL);
}

cJSON *object(void) {
    return cJSON_CreateObject();
}

cJSON *copy(const cJSON *v) {
    return v ? cJSON_Duplicate(v, 1) : cJSON_CreateNull();
}

void num(cJSON *o, const char *k, int64_t v) {
    cJSON_AddNumberToObject(o, k, (double)v);
}

const AppError ERR_INVALID_INPUT = {CODE_INVALID_INPUT, "Invalid request fields"};

const AppError ERR_ACCESS_DENIED = {CODE_FORBIDDEN, "Access denied"};

int teacher(Client *c) {
    return eq(c->role, "TEACHER");
}

static const char SQL_ASSESSMENT[] = "SELECT * FROM assessments WHERE id=?";

cJSON *assessment(App *a, int64_t id) {
    return db_one(a, SQL_ASSESSMENT, "i", I(id));
}

static const char SQL_ATTEMPT_WITH_POLICY[] =
    "SELECT "
    "t.*,s.mode,s.title,s.owner_id,s.class_id,s.due_at,s.grade_policy,s.release_policy,s.released_at,s."
    "status AS assessment_status FROM attempts t JOIN assessments s ON s.id=t.assessment_id WHERE "
    "t.id=?";

cJSON *attempt(App *a, int64_t id) {
    return db_one(a, SQL_ATTEMPT_WITH_POLICY, "i", I(id));
}

int row_exists(App *a, const char *sql, int64_t x, int64_t y) {
    cJSON *r = db_one(a, sql, "ii", I(x), I(y));
    int found = r != NULL;
    cJSON_Delete(r);
    return found;
}

static const char SQL_IS_ROOM_MEMBER[] =
    "SELECT 1 FROM room_members WHERE assessment_id=? AND user_id=?";

int member(App *a, int64_t room, int64_t user) {
    return row_exists(a, SQL_IS_ROOM_MEMBER, room, user);
}

static const char SQL_REQUIRED_RECIPIENT[] =
    "SELECT 1 FROM recipients WHERE assessment_id=? AND user_id=? AND status='REQUIRED'";
static const char SQL_ANY_RECIPIENT[] = "SELECT 1 FROM recipients WHERE assessment_id=? AND user_id=?";

int recipient(App *a, int64_t exam, int64_t user, int required) {
    return row_exists(a, required ? SQL_REQUIRED_RECIPIENT : SQL_ANY_RECIPIENT, exam, user);
}

static const char SQL_ACTIVE_CLASS_MEMBER[] =
    "SELECT 1 FROM class_members WHERE class_id=? AND user_id=? AND status='ACTIVE'";

int class_member(App *a, int64_t cls, int64_t user) {
    return row_exists(a, SQL_ACTIVE_CLASS_MEMBER, cls, user);
}

int owns_attempt(Client *c, const cJSON *t) {
    return jint(t, "user_id") == c->user_id;
}

static const char SQL_UNMANAGED_TARGET[] = "SELECT 1 FROM assessment_targets x JOIN classes c ON "
                                           "c.id=x.class_id WHERE x.assessment_id=? AND c.owner_id<>?";
const char SQL_OWNS_CLASS[] = "SELECT 1 FROM classes WHERE id=? AND owner_id=?";

// Giáo viên phải còn quản lý tất cả lớp đích khi xem bài tập giao chung.
int reads_attempt(App *a, Client *c, const cJSON *t) {
    if (eq(c->role, "STUDENT") && owns_attempt(c, t))
        return 1;
    if (!teacher(c) || jint(t, "owner_id") != c->user_id || eq(jstr(t, "mode"), "PRACTICE"))
        return 0;
    if (eq(jstr(t, "mode"), "HOMEWORK") &&
        row_exists(a, SQL_UNMANAGED_TARGET, jint(t, "assessment_id"), c->user_id))
        return 0;
    return !jint(t, "class_id") || row_exists(a, SQL_OWNS_CLASS, jint(t, "class_id"), c->user_id);
}

const AppError ERR_INSUFFICIENT_QUESTIONS = {CODE_INSUFFICIENT_QUESTIONS,
                                             "Not enough approved questions"};
const AppError ERR_ATTEMPT_CREATE_FAILED = {CODE_INTERNAL_ERROR, "Could not create attempt"};
