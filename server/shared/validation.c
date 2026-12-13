#include "assessment.h"

int is_role(Client *c, const char *role) {
    return strcmp(c->role, role) == 0;
}

int editor(Client *c) {
    return is_role(c, "TEACHER") || is_role(c, "ADMIN");
}

int has_field(cJSON *d, const char *key) {
    return cJSON_GetObjectItemCaseSensitive(d, key) != NULL;
}

int string_field(cJSON *d, const char *key) {
    return cJSON_IsString(cJSON_GetObjectItemCaseSensitive(d, key));
}

int meaningful_text(const char *value, size_t max) {
    if (!text_ok(value, 1, max))
        return 0;
    for (const unsigned char *p = (const unsigned char *)value; *p; ++p)
        if (!isspace(*p))
            return 1;
    return 0;
}

int one_of(const char *value, const char *a, const char *b, const char *c) {
    return value && (!strcmp(value, a) || (b && !strcmp(value, b)) || (c && !strcmp(value, c)));
}

const AppError ERR_INVALID_ARGUMENT = {CODE_INVALID_ARGUMENT, "Invalid request fields"};

const AppError ERR_MANAGEMENT_DENIED = {CODE_FORBIDDEN, "Operation is outside your authority"};

cJSON *list_response(cJSON *rows) {
    if (!rows)
        return fail(ERR_PERSIST_FAILED);
    cJSON *result = cJSON_CreateObject();
    cJSON_AddItemToObject(result, "items", rows);
    return ok(result);
}

cJSON *identifier(int64_t id) {
    cJSON *result = cJSON_CreateObject();
    cJSON_AddNumberToObject(result, "id", (double)id);
    return result;
}

int approved_topic(App *a, int64_t id) {
    cJSON *row = db_one(a, SQL_APPROVED_TOPIC, "i", (sqlite3_int64)id);
    int exists = row != NULL;
    cJSON_Delete(row);
    return exists;
}

static const char SQL_OWNED_CLASS[] = "SELECT id FROM classes WHERE id=? AND owner_id=?";

int owns_class(App *a, Client *c, int64_t id) {
    if (!is_role(c, "TEACHER"))
        return 0;
    cJSON *row = db_one(a, SQL_OWNED_CLASS, "ii", (sqlite3_int64)id, (sqlite3_int64)c->user_id);
    int exists = row != NULL;
    cJSON_Delete(row);
    return exists;
}
