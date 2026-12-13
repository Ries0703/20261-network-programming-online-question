#include "handlers.h"

static const char SQL_OWNED_HOMEWORK[] =
    "SELECT a.* FROM assessments a WHERE a.id=? AND a.mode='HOMEWORK' AND a.owner_id=? AND NOT "
    "EXISTS(SELECT 1 FROM assessment_targets t JOIN classes cl ON cl.id=t.class_id WHERE "
    "t.assessment_id=a.id AND cl.owner_id<>?)";

static cJSON *owned_homework(App *a, Client *c, int64_t id) {
    if (!is_role(c, "TEACHER"))
        return NULL;
    return db_one(a, SQL_OWNED_HOMEWORK, "iii", (sqlite3_int64)id, (sqlite3_int64)c->user_id,
                  (sqlite3_int64)c->user_id);
}

static int filter_fields(App *a, cJSON *d, int64_t *topic, const char **difficulty) {
    *topic = 0;
    *difficulty = NULL;
    if (has_field(d, "topic_id") &&
        (!valid_int(d, "topic_id", 1, INT32_MAX, topic) || !approved_topic(a, *topic)))
        return 0;
    if (has_field(d, "difficulty")) {
        *difficulty = jstr(d, "difficulty");
        if (!one_of(*difficulty, "EASY", "MEDIUM", "HARD"))
            return 0;
    }
    return 1;
}

static const AppError ERR_INSUFFICIENT_HOMEWORK_POOL = {CODE_INSUFFICIENT_QUESTIONS,
                                                        "Approved question source is too small"};
static const char SQL_PUBLISH_HOMEWORK[] =
    "INSERT INTO "
    "assessments(mode,title,owner_id,question_count,duration_seconds,opens_at,due_at,quota,grade_policy,"
    "release_policy,topic_id,difficulty,status,created_at) "
    "VALUES('HOMEWORK',?,?,?,?,?,?,?,?,?,nullif(?,0),nullif(?,''),'PUBLISHED',?)";
static const char SQL_ADD_TARGET[] =
    "INSERT INTO assessment_targets(assessment_id,class_id) VALUES(?,?)";
// Một sinh viên học hai lớp chỉ nhận một bài. recipient_classes vẫn lưu đủ hai lớp nguồn.
static const char SQL_ASSIGN_RECIPIENTS[] =
    "INSERT OR IGNORE INTO recipients(assessment_id,user_id,status,assigned_at) SELECT "
    "?,m.user_id,'REQUIRED',? FROM class_members m JOIN users u ON u.id=m.user_id WHERE m.class_id=? "
    "AND m.status='ACTIVE' AND u.role='STUDENT' AND u.active=1";
static const char SQL_RECORD_SOURCE_CLASSES[] =
    "INSERT INTO recipient_classes(assessment_id,user_id,class_id) SELECT ?,m.user_id,? FROM "
    "class_members m JOIN users u ON u.id=m.user_id WHERE m.class_id=? AND m.status='ACTIVE' AND "
    "u.role='STUDENT' AND u.active=1";
static const char SQL_RECIPIENT_IDS[] = "SELECT user_id FROM recipients WHERE assessment_id=?";

static cJSON *homework_create(App *a, Client *c, cJSON *d) {
    if (!is_role(c, "TEACHER"))
        return fail(ERR_MANAGEMENT_DENIED);
    int64_t count, duration, opens, due, quota = 1, topic;
    const char *title = jstr(d, "title"), *difficulty;
    const char *grade = has_field(d, "grade_policy") ? jstr(d, "grade_policy") : "FIRST";
    const char *release = has_field(d, "release_policy") ? jstr(d, "release_policy") : "AFTER_CLOSE";
    cJSON *classes = cJSON_GetObjectItemCaseSensitive(d, "class_ids");
    int class_count = cJSON_GetArraySize(classes);
    int64_t now = time(NULL);
    if (!meaningful_text(title, 200) || !cJSON_IsArray(classes) || class_count < 1 ||
        class_count > 100 || !valid_int(d, "question_count", 1, 100, &count) ||
        !valid_int(d, "duration_seconds", 1, 7200, &duration) ||
        !valid_int(d, "opens_at", 0, INT64_C(4102444800), &opens) ||
        !valid_int(d, "due_at", 1, INT64_C(4102444800), &due) || due <= opens || due <= now ||
        due - opens < duration || (has_field(d, "quota") && !valid_int(d, "quota", 1, 10, &quota)) ||
        !one_of(grade, "FIRST", "LATEST", "BEST") || !one_of(release, "AFTER_CLOSE", "MANUAL", NULL) ||
        !filter_fields(a, d, &topic, &difficulty))
        return fail(ERR_INVALID_ARGUMENT);
    int64_t ids[100];
    int unique = 0;
    cJSON *entry;
    cJSON_ArrayForEach(entry, classes) {
        if (!cJSON_IsNumber(entry) || entry->valuedouble < 1 || entry->valuedouble > INT32_MAX ||
            (double)(int64_t)entry->valuedouble != entry->valuedouble)
            return fail(ERR_INVALID_ARGUMENT);
        int64_t id = (int64_t)entry->valuedouble;
        int duplicate = 0;
        for (int i = 0; i < unique; ++i)
            if (ids[i] == id)
                duplicate = 1;
        if (duplicate)
            continue;
        if (!owns_class(a, c, id))
            return fail(ERR_MANAGEMENT_DENIED);
        ids[unique++] = id;
    }
    if (!selection_valid(a, d, count))
        return fail(ERR_INVALID_ARGUMENT);
    if (!has_field(d, "selection")) {
        cJSON *sample = select_paper(a, d, count, topic, difficulty);
        int enough = cJSON_GetArraySize(sample) == count;
        cJSON_Delete(sample);
        if (!enough)
            return fail(ERR_INSUFFICIENT_HOMEWORK_POOL);
    }
    if (db_run(a, SQL_PUBLISH_HOMEWORK, "siiiiiissisi", title, (sqlite3_int64)c->user_id,
               (sqlite3_int64)count, (sqlite3_int64)duration, (sqlite3_int64)opens, (sqlite3_int64)due,
               (sqlite3_int64)quota, grade, release, (sqlite3_int64)topic, difficulty ? difficulty : "",
               (sqlite3_int64)now) != SQLITE_OK)
        return fail(ERR_PERSIST_FAILED);
    int64_t id = sqlite3_last_insert_rowid(a->db);
    if (!selection_save(a, id, d))
        return fail(ERR_PERSIST_FAILED);
    for (int i = 0; i < unique; ++i) {
        if (db_run(a, SQL_ADD_TARGET, "ii", (sqlite3_int64)id, (sqlite3_int64)ids[i]) != SQLITE_OK ||
            db_run(a, SQL_ASSIGN_RECIPIENTS, "iii", (sqlite3_int64)id, (sqlite3_int64)now,
                   (sqlite3_int64)ids[i]) != SQLITE_OK ||
            db_run(a, SQL_RECORD_SOURCE_CLASSES, "iii", (sqlite3_int64)id, (sqlite3_int64)ids[i],
                   (sqlite3_int64)ids[i]) != SQLITE_OK)
            return fail(ERR_PERSIST_FAILED);
    }
    cJSON *recipients = db_all(a, SQL_RECIPIENT_IDS, "i", (sqlite3_int64)id);
    if (!recipients)
        return fail(ERR_PERSIST_FAILED);
    cJSON *result = identifier(id);
    cJSON_AddNumberToObject(result, "assessment_id", (double)id);
    cJSON_AddNumberToObject(result, "recipient_count", cJSON_GetArraySize(recipients));
    cJSON_ArrayForEach(entry, recipients) {
        cJSON *notice = identifier(id);
        cJSON_AddNumberToObject(notice, "assessment_id", (double)id);
        cJSON_AddStringToObject(notice, "title", title);
        notify_user(a, jint(entry, "user_id"), "HOMEWORK_ASSIGNED", notice);
    }
    cJSON_Delete(recipients);
    audit_log(a, c->user_id, "HOMEWORK_CREATE", id, title);
    return ok(result);
}

static const char SQL_TEACHER_HOMEWORK[] =
    "SELECT a.id,a.id AS "
    "assessment_id,a.title,a.status,a.owner_id,a.question_count,a.duration_seconds,a.opens_at,a.due_at,"
    "a.quota,a.grade_policy,a.release_policy,a.released_at,a.topic_id,a.difficulty,NULL AS "
    "own_attempt_id FROM assessments a WHERE a.mode='HOMEWORK' AND a.owner_id=? AND NOT EXISTS (SELECT "
    "1 FROM assessment_targets t JOIN classes cl ON cl.id=t.class_id WHERE t.assessment_id=a.id AND "
    "cl.owner_id<>?) ORDER BY a.id DESC";
static const char SQL_STUDENT_HOMEWORK[] =
    "SELECT a.id,a.id AS "
    "assessment_id,a.title,a.status,a.owner_id,a.question_count,a.duration_seconds,a.opens_at,a.due_at,"
    "a.quota,a.grade_policy,a.release_policy,a.released_at,a.topic_id,a.difficulty,r.status AS "
    "recipient_status,(SELECT x.id FROM attempts x WHERE x.assessment_id=a.id AND x.user_id=? AND "
    "x.status='ACTIVE' ORDER BY x.ordinal LIMIT 1) AS own_attempt_id FROM assessments a JOIN recipients "
    "r ON r.assessment_id=a.id WHERE a.mode='HOMEWORK' AND r.user_id=? AND r.status<>'VOID' ORDER BY "
    "a.id DESC";

static cJSON *homework_list(App *a, Client *c) {
    cJSON *rows;
    if (is_role(c, "TEACHER")) {
        rows =
            db_all(a, SQL_TEACHER_HOMEWORK, "ii", (sqlite3_int64)c->user_id, (sqlite3_int64)c->user_id);
    } else if (is_role(c, "STUDENT")) {
        rows =
            db_all(a, SQL_STUDENT_HOMEWORK, "ii", (sqlite3_int64)c->user_id, (sqlite3_int64)c->user_id);
    } else
        return fail(ERR_MANAGEMENT_DENIED);
    return list_response(rows);
}

static const char SQL_ORDER_LATEST[] = "ordinal DESC";
static const char SQL_ORDER_BEST[] = "score DESC,ordinal ASC";
static const char SQL_ORDER_FIRST[] = "ordinal ASC";
static const char SQL_RECIPIENT_ACTIVITY[] =
    "SELECT r.user_id,u.username,r.status AS recipient_status,r.assigned_at,(SELECT count(*) FROM "
    "attempts x WHERE x.assessment_id=r.assessment_id AND x.user_id=r.user_id) AS "
    "attempts_started,(SELECT count(*) FROM answers z JOIN attempts x ON x.id=z.attempt_id WHERE "
    "x.assessment_id=r.assessment_id AND x.user_id=r.user_id) AS answers_saved,(SELECT count(*) FROM "
    "attempts x WHERE x.assessment_id=r.assessment_id AND x.user_id=r.user_id AND x.end_reason IN "
    "('MANUAL','SUBMITTED','SUBMIT')) AS manual_submissions,(SELECT count(*) FROM attempts x WHERE "
    "x.assessment_id=r.assessment_id AND x.user_id=r.user_id AND x.end_reason='TIMEOUT') AS timeouts "
    "FROM recipients r JOIN users u ON u.id=r.user_id WHERE r.assessment_id=? ORDER BY r.user_id";
static const char SQL_RECIPIENT_SOURCES[] =
    "SELECT class_id FROM recipient_classes WHERE assessment_id=? AND user_id=? ORDER BY class_id";
static const char SQL_RECIPIENT_ATTEMPTS[] =
    "SELECT "
    "x.id,x.ordinal,x.status,x.started_at,x.deadline_at,x.finalized_at,x.end_reason,x.correct_count,x."
    "valid_count,x.score,(SELECT count(*) FROM answers z WHERE z.attempt_id=x.id) AS "
    "answered_count,(SELECT count(*) FROM attempt_items it WHERE it.attempt_id=x.id) AS item_count FROM "
    "attempts x WHERE x.assessment_id=? AND x.user_id=? ORDER BY x.ordinal";
static const char SQL_REPRESENTATIVE_GRADE[] =
    "SELECT id AS attempt_id,ordinal,correct_count,valid_count,score FROM attempts WHERE "
    "assessment_id=? AND user_id=? AND status='FINALIZED' AND valid_count>0 ORDER BY %s LIMIT 1";

static cJSON *homework_results(App *a, Client *c, cJSON *d) {
    int64_t id;
    if (!valid_int(d, "assessment_id", 1, INT32_MAX, &id))
        return fail(ERR_INVALID_ARGUMENT);
    cJSON *assessment = owned_homework(a, c, id);
    if (!assessment)
        return fail(ERR_MANAGEMENT_DENIED);
    const char *policy = jstr(assessment, "grade_policy");
    const char *order = !strcmp(policy, "LATEST") ? SQL_ORDER_LATEST
                        : !strcmp(policy, "BEST") ? SQL_ORDER_BEST
                                                  : SQL_ORDER_FIRST;
    cJSON *rows = db_all(a, SQL_RECIPIENT_ACTIVITY, "i", (sqlite3_int64)id);
    if (!rows) {
        cJSON_Delete(assessment);
        return fail(ERR_PERSIST_FAILED);
    }
    int assigned_ever = 0, required = 0, started = 0, answered = 0, complete = 0, manual = 0,
        timeout = 0, grade_count = 0, grade_required = 0;
    double sum = 0;
    cJSON *row;
    cJSON_ArrayForEach(row, rows) {
        int64_t user_id = jint(row, "user_id");
        cJSON *sources =
            db_all(a, SQL_RECIPIENT_SOURCES, "ii", (sqlite3_int64)id, (sqlite3_int64)user_id);
        cJSON *source_ids = cJSON_CreateArray(), *source;
        cJSON_ArrayForEach(source, sources)
            cJSON_AddItemToArray(source_ids, cJSON_CreateNumber((double)jint(source, "class_id")));
        cJSON_Delete(sources);
        cJSON_AddItemToObject(row, "source_class_ids", source_ids);
        cJSON *attempts =
            db_all(a, SQL_RECIPIENT_ATTEMPTS, "ii", (sqlite3_int64)id, (sqlite3_int64)user_id);
        cJSON_AddItemToObject(row, "attempts", attempts ? attempts : cJSON_CreateArray());
        char sql[512];
        snprintf(sql, sizeof(sql), SQL_REPRESENTATIVE_GRADE, order);
        cJSON *grade = db_one(a, sql, "ii", (sqlite3_int64)id, (sqlite3_int64)user_id);
        int is_required = !strcmp(jstr(row, "recipient_status"), "REQUIRED");
        int is_void = !strcmp(jstr(row, "recipient_status"), "VOID");
        if (!is_void)
            ++assigned_ever;
        if (is_void) {
            cJSON_Delete(grade);
            grade = NULL;
        }
        if (grade) {
            ++grade_count;
            if (is_required)
                ++grade_required;
            sum += cJSON_GetObjectItemCaseSensitive(grade, "score")->valuedouble;
        }
        cJSON_AddItemToObject(row, "representative_grade", grade ? grade : cJSON_CreateNull());
        int fully_answered = 0;
        cJSON *attempt;
        cJSON_ArrayForEach(attempt, attempts) if (jint(attempt, "item_count") > 0 &&
                                                  jint(attempt, "answered_count") ==
                                                      jint(attempt, "item_count")) fully_answered = 1;
        cJSON_AddBoolToObject(row, "answered_all", fully_answered);
        if (is_required) {
            ++required;
            if (jint(row, "attempts_started"))
                ++started;
            if (jint(row, "answers_saved"))
                ++answered;
            if (fully_answered)
                ++complete;
            if (jint(row, "manual_submissions"))
                ++manual;
            if (jint(row, "timeouts"))
                ++timeout;
        }
    }
    cJSON *result = cJSON_CreateObject(), *summary = cJSON_CreateObject();
    cJSON_AddNumberToObject(summary, "assigned_ever", assigned_ever);
    cJSON_AddNumberToObject(summary, "required", required);
    cJSON_AddNumberToObject(summary, "started", started);
    cJSON_AddNumberToObject(summary, "answered", answered);
    cJSON_AddNumberToObject(summary, "answered_all", complete);
    cJSON_AddNumberToObject(summary, "manual_submitted", manual);
    cJSON_AddNumberToObject(summary, "timeout", timeout);
    cJSON_AddNumberToObject(summary, "valid_grade_count", grade_count);
    cJSON_AddNumberToObject(summary, "required_with_grade", grade_required);
    if (grade_count)
        cJSON_AddNumberToObject(summary, "mean_score", sum / grade_count);
    else
        cJSON_AddNullToObject(summary, "mean_score");
    cJSON_AddItemToObject(result, "assessment", assessment);
    cJSON_AddItemToObject(result, "items", rows);
    cJSON_AddItemToObject(result, "summary", summary);
    return ok(result);
}

static const AppError ERR_CANCELLED_HOMEWORK = {CODE_CONFLICT, "Cancelled homework cannot be released"};
static const char SQL_RELEASE_TOTALS[] =
    "UPDATE assessments SET released_at=coalesce(released_at,?) WHERE id=?";
static const char SQL_RELEASE_TIME[] =
    "SELECT id AS assessment_id,released_at FROM assessments WHERE id=?";
static const char MSG_TOTAL_ONLY[] =
    "Early total scores may reveal answers; feedback stays closed until the due time.";
static const char SQL_RELEASE_RECIPIENTS[] =
    "SELECT user_id FROM recipients WHERE assessment_id=? AND status<>'VOID'";

static cJSON *homework_release(App *a, Client *c, cJSON *d) {
    int64_t id;
    if (!valid_int(d, "assessment_id", 1, INT32_MAX, &id))
        return fail(ERR_INVALID_ARGUMENT);
    cJSON *assessment = owned_homework(a, c, id);
    if (!assessment)
        return fail(ERR_MANAGEMENT_DENIED);
    if (!strcmp(jstr(assessment, "status"), "CANCELLED")) {
        cJSON_Delete(assessment);
        return fail(ERR_CANCELLED_HOMEWORK);
    }
    cJSON_Delete(assessment);
    if (db_run(a, SQL_RELEASE_TOTALS, "ii", (sqlite3_int64)time(NULL), (sqlite3_int64)id) != SQLITE_OK)
        return fail(ERR_PERSIST_FAILED);
    cJSON *result = db_one(a, SQL_RELEASE_TIME, "i", (sqlite3_int64)id);
    if (!result)
        return fail(ERR_PERSIST_FAILED);
    cJSON_AddBoolToObject(result, "total_only", 1);
    cJSON_AddStringToObject(result, "notice", MSG_TOTAL_ONLY);
    cJSON *recipients = db_all(a, SQL_RELEASE_RECIPIENTS, "i", (sqlite3_int64)id), *recipient;
    cJSON_ArrayForEach(recipient, recipients) notify_user(
        a, jint(recipient, "user_id"), "HOMEWORK_TOTAL_RELEASED", cJSON_Duplicate(result, 1));
    cJSON_Delete(recipients);
    audit_log(a, c->user_id, "HOMEWORK_RELEASE", id, "TOTAL_ONLY");
    return ok(result);
}

cJSON *handle_homework(App *a, Client *c, const char *type, cJSON *data) {
    if (!strcmp(type, "HOMEWORK_CREATE"))
        return homework_create(a, c, data);
    if (!strcmp(type, "HOMEWORK_LIST"))
        return homework_list(a, c);
    if (!strcmp(type, "HOMEWORK_RESULTS"))
        return homework_results(a, c, data);
    if (!strcmp(type, "HOMEWORK_RELEASE"))
        return homework_release(a, c, data);
    return NULL;
}
