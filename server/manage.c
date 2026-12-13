#include "app.h"
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int is_role(Client *c, const char *role) {
    return strcmp(c->role, role) == 0;
}

static int editor(Client *c) {
    return is_role(c, "TEACHER") || is_role(c, "ADMIN");
}

static int has(cJSON *d, const char *key) {
    return cJSON_GetObjectItemCaseSensitive(d, key) != NULL;
}

static int string_field(cJSON *d, const char *key) {
    return cJSON_IsString(cJSON_GetObjectItemCaseSensitive(d, key));
}

static int meaningful_text(const char *value, size_t max) {
    if (!text_ok(value, 1, max))
        return 0;
    for (const unsigned char *p = (const unsigned char *)value; *p; ++p)
        if (!isspace(*p))
            return 1;
    return 0;
}

static int one_of(const char *value, const char *a, const char *b, const char *c) {
    return value && (!strcmp(value, a) || (b && !strcmp(value, b)) || (c && !strcmp(value, c)));
}

static const AppError ERR_INVALID_ARGUMENT = {CODE_INVALID_ARGUMENT, "Invalid request fields"};

static const AppError ERR_MANAGEMENT_DENIED = {CODE_FORBIDDEN, "Operation is outside your authority"};

static cJSON *items(cJSON *rows) {
    if (!rows)
        return fail(ERR_PERSIST_FAILED);
    cJSON *result = cJSON_CreateObject();
    cJSON_AddItemToObject(result, "items", rows);
    return ok(result);
}

static cJSON *identifier(int64_t id) {
    cJSON *result = cJSON_CreateObject();
    cJSON_AddNumberToObject(result, "id", (double)id);
    return result;
}

static int approved_topic(App *a, int64_t id) {
    cJSON *row = db_one(a, SQL_APPROVED_TOPIC, "i", (sqlite3_int64)id);
    int exists = row != NULL;
    cJSON_Delete(row);
    return exists;
}

static const char SQL_OWNED_CLASS[] = "SELECT id FROM classes WHERE id=? AND owner_id=?";

static int owns_class(App *a, Client *c, int64_t id) {
    if (!is_role(c, "TEACHER"))
        return 0;
    cJSON *row = db_one(a, SQL_OWNED_CLASS, "ii", (sqlite3_int64)id, (sqlite3_int64)c->user_id);
    int exists = row != NULL;
    cJSON_Delete(row);
    return exists;
}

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
    if (has(d, "topic_id") &&
        (!valid_int(d, "topic_id", 1, INT32_MAX, topic) || !approved_topic(a, *topic)))
        return 0;
    if (has(d, "difficulty")) {
        *difficulty = jstr(d, "difficulty");
        if (!one_of(*difficulty, "EASY", "MEDIUM", "HARD"))
            return 0;
    }
    return 1;
}

static const char SQL_FIND_TOPIC[] = "SELECT id FROM topics WHERE name=?";
static const AppError ERR_TOPIC_EXISTS = {CODE_CONFLICT, "A topic with this name already exists"};
static const char SQL_CREATE_TOPIC[] =
    "INSERT INTO topics(name,status,creator_id) VALUES(?,'APPROVED',?)";

static cJSON *topic_create(App *a, Client *c, cJSON *d) {
    if (!is_role(c, "ADMIN"))
        return fail(ERR_MANAGEMENT_DENIED);
    const char *name = jstr(d, "name");
    if (!string_field(d, "name") || !meaningful_text(name, 120))
        return fail(ERR_INVALID_ARGUMENT);
    cJSON *existing = db_one(a, SQL_FIND_TOPIC, "s", name);
    if (existing) {
        cJSON_Delete(existing);
        return fail(ERR_TOPIC_EXISTS);
    }
    if (db_run(a, SQL_CREATE_TOPIC, "si", name, (sqlite3_int64)c->user_id) != SQLITE_OK)
        return fail(ERR_PERSIST_FAILED);
    int64_t id = sqlite3_last_insert_rowid(a->db);
    audit_log(a, c->user_id, "TOPIC_CREATE", id, name);
    cJSON *result = identifier(id);
    cJSON_AddStringToObject(result, "name", name);
    cJSON_AddStringToObject(result, "status", "APPROVED");
    return ok(result);
}

static const char SQL_CREATE_QUESTION[] =
    "INSERT INTO "
    "questions(version,topic_id,difficulty,prompt,choices_json,correct_choice,explanation,status,"
    "creator_id,created_at) VALUES(1,?,?,?,?,?,?,'PENDING',?,?)";

static cJSON *question_create(App *a, Client *c, cJSON *d) {
    if (!editor(c))
        return fail(ERR_MANAGEMENT_DENIED);
    int64_t topic;
    const char *difficulty = jstr(d, "difficulty"), *prompt = jstr(d, "prompt");
    const char *key = jstr(d, "correct_choice"), *explanation = jstr(d, "explanation");
    cJSON *choices = cJSON_GetObjectItemCaseSensitive(d, "choices");
    if (!valid_int(d, "topic_id", 1, INT32_MAX, &topic) || !approved_topic(a, topic) ||
        !one_of(difficulty, "EASY", "MEDIUM", "HARD") || !meaningful_text(prompt, 8000) || !key ||
        strlen(key) != 1 || !strchr("ABCD", key[0]) || !cJSON_IsObject(choices) ||
        cJSON_GetArraySize(choices) != 4 ||
        (has(d, "explanation") && (!string_field(d, "explanation") || !text_ok(explanation, 0, 8000))))
        return fail(ERR_INVALID_ARGUMENT);
    const char *labels[] = {"A", "B", "C", "D"};
    cJSON *normalized = cJSON_CreateObject();
    for (int i = 0; i < 4; ++i) {
        const char *value = jstr(choices, labels[i]);
        if (!meaningful_text(value, 2000)) {
            cJSON_Delete(normalized);
            return fail(ERR_INVALID_ARGUMENT);
        }
        cJSON_AddStringToObject(normalized, labels[i], value);
    }
    char *serialized = cJSON_PrintUnformatted(normalized);
    cJSON_Delete(normalized);
    if (!serialized)
        return fail(ERR_PERSIST_FAILED);
    int rc = db_run(a, SQL_CREATE_QUESTION, "isssssii", (sqlite3_int64)topic, difficulty, prompt,
                    serialized, key, explanation ? explanation : "", (sqlite3_int64)c->user_id,
                    (sqlite3_int64)time(NULL));
    free(serialized);
    if (rc != SQLITE_OK)
        return fail(ERR_PERSIST_FAILED);
    int64_t id = sqlite3_last_insert_rowid(a->db);
    audit_log(a, c->user_id, "QUESTION_CREATE", id, "PENDING");
    cJSON *result = identifier(id);
    cJSON_AddStringToObject(result, "status", "PENDING");
    return ok(result);
}

static const char SQL_LIST_QUESTIONS[] =
    "SELECT q.*,t.name AS topic_name FROM questions q JOIN topics t ON t.id=q.topic_id WHERE (?='ADMIN' "
    "OR q.creator_id=? OR q.status='APPROVED') AND (?='' OR q.status=?) ORDER BY q.id DESC";

static cJSON *question_list(App *a, Client *c, cJSON *d) {
    if (!editor(c))
        return fail(ERR_MANAGEMENT_DENIED);
    const char *status = jstr(d, "status");
    if (has(d, "status") && (!status || !(one_of(status, "DRAFT", "PENDING", "APPROVED") ||
                                          one_of(status, "REJECTED", "REVISION_REQUIRED", NULL))))
        return fail(ERR_INVALID_ARGUMENT);
    cJSON *rows = db_all(a, SQL_LIST_QUESTIONS, "siss", c->role, (sqlite3_int64)c->user_id,
                         status ? status : "", status ? status : "");
    cJSON *row;
    cJSON_ArrayForEach(row, rows) {
        cJSON *choices = cJSON_Parse(jstr(row, "choices_json"));
        cJSON_DeleteItemFromObjectCaseSensitive(row, "choices_json");
        cJSON_AddItemToObject(row, "choices", choices ? choices : cJSON_CreateObject());
    }
    return items(rows);
}

static const char MSG_DEACTIVATED[] = "Deactivated by administrator";
static const char SQL_QUESTION_REVIEW_STATE[] = "SELECT status,creator_id FROM questions WHERE id=?";
static const AppError ERR_QUESTION_NOT_FOUND = {CODE_NOT_FOUND, "Question not found"};
static const AppError ERR_QUESTION_NOT_APPROVED = {CODE_CONFLICT, "Question is not approved"};
static const AppError ERR_QUESTION_NOT_PENDING = {CODE_CONFLICT, "Question is no longer pending"};
static const char SQL_REVIEW_QUESTION[] =
    "UPDATE questions SET status=?,review_comment=? WHERE id=? AND status=?";

static cJSON *question_review(App *a, Client *c, const char *type, cJSON *d) {
    if (!is_role(c, "ADMIN"))
        return fail(ERR_MANAGEMENT_DENIED);
    int64_t id;
    const char *decision = jstr(d, "decision"), *comment = jstr(d, "comment");
    int deactivate = !strcmp(type, "QUESTION_DEACTIVATE");
    const char *expected = deactivate ? "APPROVED" : "PENDING";
    if (deactivate) {
        decision = "REJECTED";
        if (!has(d, "comment"))
            comment = MSG_DEACTIVATED;
    }
    if (!valid_int(d, "question_id", 1, INT32_MAX, &id) ||
        !one_of(decision, "APPROVED", "REJECTED", "REVISION_REQUIRED") ||
        (has(d, "comment") && (!string_field(d, "comment") || !text_ok(comment, 0, 2000))) ||
        (decision && strcmp(decision, "APPROVED") && !meaningful_text(comment, 2000)))
        return fail(ERR_INVALID_ARGUMENT);
    cJSON *row = db_one(a, SQL_QUESTION_REVIEW_STATE, "i", (sqlite3_int64)id);
    if (!row)
        return fail(ERR_QUESTION_NOT_FOUND);
    if (strcmp(jstr(row, "status"), expected)) {
        cJSON_Delete(row);
        return fail(deactivate ? ERR_QUESTION_NOT_APPROVED : ERR_QUESTION_NOT_PENDING);
    }
    int64_t author = jint(row, "creator_id");
    cJSON_Delete(row);
    if (db_run(a, SQL_REVIEW_QUESTION, "ssis", decision, comment ? comment : "", (sqlite3_int64)id,
               expected) != SQLITE_OK)
        return fail(ERR_PERSIST_FAILED);
    audit_log(a, c->user_id, type, id, decision);
    cJSON *result = identifier(id);
    cJSON_AddStringToObject(result, "status", decision);
    notify_user(a, author, "QUESTION_REVIEWED", cJSON_Duplicate(result, 1));
    return ok(result);
}

static const char SQL_CREATE_CLASS[] =
    "INSERT INTO classes(name,description,privacy,code,owner_id,created_at) "
    "VALUES(?,?,?,upper(hex(randomblob(6))),?,?)";
static const char SQL_CLASS_CODE[] = "SELECT id,code FROM classes WHERE id=?";

static cJSON *class_create(App *a, Client *c, cJSON *d) {
    if (!is_role(c, "TEACHER"))
        return fail(ERR_MANAGEMENT_DENIED);
    const char *name = jstr(d, "name"), *description = jstr(d, "description"),
               *privacy = jstr(d, "privacy");
    if (!meaningful_text(name, 120) ||
        (has(d, "description") && (!string_field(d, "description") || !text_ok(description, 0, 2000))) ||
        !one_of(privacy, "PUBLIC", "PRIVATE", "RESTRICTED"))
        return fail(ERR_INVALID_ARGUMENT);
    if (db_run(a, SQL_CREATE_CLASS, "sssii", name, description ? description : "", privacy,
               (sqlite3_int64)c->user_id, (sqlite3_int64)time(NULL)) != SQLITE_OK)
        return fail(ERR_PERSIST_FAILED);
    int64_t id = sqlite3_last_insert_rowid(a->db);
    audit_log(a, c->user_id, "CLASS_CREATE", id, privacy);
    return ok(db_one(a, SQL_CLASS_CODE, "i", (sqlite3_int64)id));
}

static const char SQL_TEACHER_CLASSES[] =
    "SELECT id,id AS class_id,name,description,privacy,code,owner_id,'OWNER' AS member_status FROM "
    "classes WHERE owner_id=? ORDER BY id DESC";
static const char SQL_STUDENT_CLASSES[] =
    "SELECT cl.id,cl.id AS class_id,cl.name,cl.description,cl.privacy,cl.owner_id,m.status AS "
    "member_status FROM classes cl LEFT JOIN class_members m ON m.class_id=cl.id AND m.user_id=? WHERE "
    "cl.privacy='PUBLIC' OR m.user_id IS NOT NULL ORDER BY cl.id DESC";

static cJSON *class_list(App *a, Client *c) {
    if (is_role(c, "TEACHER"))
        return items(db_all(a, SQL_TEACHER_CLASSES, "i", (sqlite3_int64)c->user_id));
    if (!is_role(c, "STUDENT"))
        return fail(ERR_MANAGEMENT_DENIED);
    return items(db_all(a, SQL_STUDENT_CLASSES, "i", (sqlite3_int64)c->user_id));
}

static const char SQL_CLASS_ACCESS[] = "SELECT privacy,code FROM classes WHERE id=?";
static const AppError ERR_CLASS_NOT_FOUND = {CODE_NOT_FOUND, "Class not found"};
static const char SQL_MEMBERSHIP_STATE[] =
    "SELECT status FROM class_members WHERE class_id=? AND user_id=?";
static const char SQL_JOIN_CLASS[] =
    "INSERT INTO class_members(class_id,user_id,status,joined_at) VALUES(?,?,?,?)";

static cJSON *class_join(App *a, Client *c, cJSON *d) {
    if (!is_role(c, "STUDENT"))
        return fail(ERR_MANAGEMENT_DENIED);
    int64_t id;
    const char *code = jstr(d, "code");
    if (!valid_int(d, "class_id", 1, INT32_MAX, &id) ||
        (has(d, "code") && (!string_field(d, "code") || !text_ok(code, 0, 64))))
        return fail(ERR_INVALID_ARGUMENT);
    cJSON *row = db_one(a, SQL_CLASS_ACCESS, "i", (sqlite3_int64)id);
    if (!row)
        return fail(ERR_CLASS_NOT_FOUND);
    const char *privacy = jstr(row, "privacy");
    cJSON *membership =
        db_one(a, SQL_MEMBERSHIP_STATE, "ii", (sqlite3_int64)id, (sqlite3_int64)c->user_id);
    if (membership) {
        cJSON_Delete(row);
        return ok(membership);
    }
    if (!strcmp(privacy, "RESTRICTED") ||
        (!strcmp(privacy, "PRIVATE") && (!code || strcmp(code, jstr(row, "code"))))) {
        cJSON_Delete(row);
        return fail(ERR_MANAGEMENT_DENIED);
    }
    const char *status = !strcmp(privacy, "PUBLIC") ? "PENDING" : "ACTIVE";
    if (db_run(a, SQL_JOIN_CLASS, "iisi", (sqlite3_int64)id, (sqlite3_int64)c->user_id, status,
               (sqlite3_int64)time(NULL)) != SQLITE_OK) {
        cJSON_Delete(row);
        return fail(ERR_PERSIST_FAILED);
    }
    cJSON_Delete(row);
    cJSON *result = identifier(id);
    cJSON_AddStringToObject(result, "status", status);
    return ok(result);
}

static const char SQL_LIST_CLASS_MEMBERS[] =
    "SELECT m.user_id,u.username,m.status,m.joined_at FROM class_members m JOIN users u ON "
    "u.id=m.user_id WHERE m.class_id=? ORDER BY m.user_id";
static const AppError ERR_STUDENT_NOT_FOUND = {CODE_NOT_FOUND, "Active Student not found"};
static const AppError ERR_MEMBERSHIP_NOT_FOUND = {CODE_NOT_FOUND, "Membership not found"};
static const AppError ERR_MEMBERSHIP_NOT_PENDING = {CODE_CONFLICT, "Membership is not pending"};
static const char SQL_APPROVE_MEMBERSHIP[] =
    "UPDATE class_members SET status='ACTIVE' WHERE class_id=? AND user_id=?";
static const char SQL_ADD_MEMBER[] =
    "INSERT INTO class_members(class_id,user_id,status,joined_at) VALUES(?,?,'ACTIVE',?) ON "
    "CONFLICT(class_id,user_id) DO UPDATE SET status='ACTIVE'";

static cJSON *class_member_action(App *a, Client *c, const char *type, cJSON *d) {
    int64_t class_id, user_id;
    if (!valid_int(d, "class_id", 1, INT32_MAX, &class_id))
        return fail(ERR_INVALID_ARGUMENT);
    if (!owns_class(a, c, class_id))
        return fail(ERR_MANAGEMENT_DENIED);
    if (!strcmp(type, "CLASS_MEMBERS"))
        return items(db_all(a, SQL_LIST_CLASS_MEMBERS, "i", (sqlite3_int64)class_id));
    if (!valid_int(d, "user_id", 1, INT32_MAX, &user_id))
        return fail(ERR_INVALID_ARGUMENT);
    cJSON *student = db_one(a, SQL_ACTIVE_STUDENT, "i", (sqlite3_int64)user_id);
    if (!student)
        return fail(ERR_STUDENT_NOT_FOUND);
    cJSON_Delete(student);
    if (!strcmp(type, "CLASS_APPROVE")) {
        cJSON *pending =
            db_one(a, SQL_MEMBERSHIP_STATE, "ii", (sqlite3_int64)class_id, (sqlite3_int64)user_id);
        if (!pending)
            return fail(ERR_MEMBERSHIP_NOT_FOUND);
        if (strcmp(jstr(pending, "status"), "PENDING")) {
            cJSON_Delete(pending);
            return fail(ERR_MEMBERSHIP_NOT_PENDING);
        }
        cJSON_Delete(pending);
        if (db_run(a, SQL_APPROVE_MEMBERSHIP, "ii", (sqlite3_int64)class_id, (sqlite3_int64)user_id) !=
            SQLITE_OK)
            return fail(ERR_PERSIST_FAILED);
    } else if (db_run(a, SQL_ADD_MEMBER, "iii", (sqlite3_int64)class_id, (sqlite3_int64)user_id,
                      (sqlite3_int64)time(NULL)) != SQLITE_OK)
        return fail(ERR_PERSIST_FAILED);
    cJSON *result = identifier(class_id);
    cJSON_AddNumberToObject(result, "user_id", (double)user_id);
    cJSON_AddStringToObject(result, "status", "ACTIVE");
    notify_user(a, user_id, "CLASS_MEMBERSHIP_ACTIVE", cJSON_Duplicate(result, 1));
    audit_log(a, c->user_id, type, class_id, "ACTIVE");
    return ok(result);
}

static const char SQL_DELETE_MEMBERSHIP[] =
    "DELETE FROM class_members WHERE class_id=? AND user_id=? AND status=?";
static const AppError ERR_NO_PENDING_REQUEST = {CODE_CONFLICT, "No pending request"};
static const AppError ERR_NO_ACTIVE_MEMBERSHIP = {CODE_CONFLICT, "No active membership"};
static const char SQL_REMOVE_WAITING_PARTICIPANT[] =
    "DELETE FROM room_members WHERE user_id=? AND assessment_id IN (SELECT id FROM assessments WHERE "
    "class_id=? AND mode='ROOM' AND status='WAITING')";

static const char MSG_MEMBER_AUDIT[] = "user_id=%lld";

static cJSON *end_membership(App *a, Client *c, const char *type, cJSON *d) {
    int leave = !strcmp(type, "CLASS_LEAVE"), reject = !strcmp(type, "CLASS_REJECT");
    int64_t class_id, user_id = c->user_id;
    if (!valid_int(d, "class_id", 1, INT32_MAX, &class_id))
        return fail(ERR_INVALID_ARGUMENT);
    if (leave) {
        if (!is_role(c, "STUDENT"))
            return fail(ERR_MANAGEMENT_DENIED);
        if (has(d, "user_id"))
            return fail(ERR_INVALID_ARGUMENT);
    } else {
        if (!owns_class(a, c, class_id))
            return fail(ERR_MANAGEMENT_DENIED);
        if (!valid_int(d, "user_id", 1, INT32_MAX, &user_id))
            return fail(ERR_INVALID_ARGUMENT);
    }
    if (db_run(a, SQL_DELETE_MEMBERSHIP, "iis", (sqlite3_int64)class_id, (sqlite3_int64)user_id,
               reject ? "PENDING" : "ACTIVE") != SQLITE_OK)
        return fail(ERR_PERSIST_FAILED);
    if (!sqlite3_changes(a->db))
        return fail(reject ? ERR_NO_PENDING_REQUEST : ERR_NO_ACTIVE_MEMBERSHIP);
    /* Published recipients and started room rosters belong to their assessments. */
    if (!reject && db_run(a, SQL_REMOVE_WAITING_PARTICIPANT, "ii", (sqlite3_int64)user_id,
                          (sqlite3_int64)class_id) != SQLITE_OK)
        return fail(ERR_PERSIST_FAILED);
    cJSON *result = identifier(class_id);
    cJSON_AddNumberToObject(result, "user_id", (double)user_id);
    cJSON_AddStringToObject(result, "status", leave ? "LEFT" : reject ? "REJECTED" : "REMOVED");
    char detail[48];
    snprintf(detail, sizeof(detail), MSG_MEMBER_AUDIT, (long long)user_id);
    audit_log(a, c->user_id, type, class_id, detail);
    if (!leave)
        notify_user(a, user_id, "CLASS_MEMBERSHIP_ENDED", cJSON_Duplicate(result, 1));
    return ok(result);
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
    const char *grade = has(d, "grade_policy") ? jstr(d, "grade_policy") : "FIRST";
    const char *release = has(d, "release_policy") ? jstr(d, "release_policy") : "AFTER_CLOSE";
    cJSON *classes = cJSON_GetObjectItemCaseSensitive(d, "class_ids");
    int class_count = cJSON_GetArraySize(classes);
    int64_t now = time(NULL);
    if (!meaningful_text(title, 200) || !cJSON_IsArray(classes) || class_count < 1 ||
        class_count > 100 || !valid_int(d, "question_count", 1, 100, &count) ||
        !valid_int(d, "duration_seconds", 1, 7200, &duration) ||
        !valid_int(d, "opens_at", 0, INT64_C(4102444800), &opens) ||
        !valid_int(d, "due_at", 1, INT64_C(4102444800), &due) || due <= opens || due <= now ||
        due - opens < duration || (has(d, "quota") && !valid_int(d, "quota", 1, 10, &quota)) ||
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
    if (!has(d, "selection")) {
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
    return items(rows);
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

static const char SQL_LIST_TOPICS[] =
    "SELECT id,name,status FROM topics WHERE status='APPROVED' ORDER BY name,id";

cJSON *handle_manage(App *a, Client *c, const char *type, cJSON *data) {
    if (!strcmp(type, "TOPICS_LIST"))
        return items(db_all(a, SQL_LIST_TOPICS, ""));
    if (!strcmp(type, "TOPIC_CREATE"))
        return topic_create(a, c, data);
    if (!strcmp(type, "QUESTION_CREATE"))
        return question_create(a, c, data);
    if (!strcmp(type, "QUESTION_LIST"))
        return question_list(a, c, data);
    if (!strcmp(type, "QUESTION_REVIEW") || !strcmp(type, "QUESTION_DEACTIVATE"))
        return question_review(a, c, type, data);
    if (!strcmp(type, "CLASS_CREATE"))
        return class_create(a, c, data);
    if (!strcmp(type, "CLASS_LIST"))
        return class_list(a, c);
    if (!strcmp(type, "CLASS_JOIN"))
        return class_join(a, c, data);
    if (one_of(type, "CLASS_LEAVE", "CLASS_REMOVE", "CLASS_REJECT"))
        return end_membership(a, c, type, data);
    if (!strcmp(type, "CLASS_ADD") || !strcmp(type, "CLASS_MEMBERS") || !strcmp(type, "CLASS_APPROVE"))
        return class_member_action(a, c, type, data);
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
