#include "handlers.h"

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
        (has_field(d, "explanation") &&
         (!string_field(d, "explanation") || !text_ok(explanation, 0, 8000))))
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
    if (has_field(d, "status") && (!status || !(one_of(status, "DRAFT", "PENDING", "APPROVED") ||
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
    return list_response(rows);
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
        if (!has_field(d, "comment"))
            comment = MSG_DEACTIVATED;
    }
    if (!valid_int(d, "question_id", 1, INT32_MAX, &id) ||
        !one_of(decision, "APPROVED", "REJECTED", "REVISION_REQUIRED") ||
        (has_field(d, "comment") && (!string_field(d, "comment") || !text_ok(comment, 0, 2000))) ||
        (decision && strcmp(decision, "APPROVED") && !meaningful_text(comment, 2000)))
        return fail(ERR_INVALID_ARGUMENT);
    // Kiểm tra trạng thái trong DB vì danh sách trên màn hình Admin có thể đã cũ.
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

static const char SQL_LIST_TOPICS[] =
    "SELECT id,name,status FROM topics WHERE status='APPROVED' ORDER BY name,id";

cJSON *handle_questions(App *a, Client *c, const char *type, cJSON *data) {
    if (!strcmp(type, "TOPICS_LIST"))
        return list_response(db_all(a, SQL_LIST_TOPICS, ""));
    if (!strcmp(type, "TOPIC_CREATE"))
        return topic_create(a, c, data);
    if (!strcmp(type, "QUESTION_CREATE"))
        return question_create(a, c, data);
    if (!strcmp(type, "QUESTION_LIST"))
        return question_list(a, c, data);
    if (!strcmp(type, "QUESTION_REVIEW") || !strcmp(type, "QUESTION_DEACTIVATE"))
        return question_review(a, c, type, data);
    return NULL;
}
