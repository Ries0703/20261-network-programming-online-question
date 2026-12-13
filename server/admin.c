#include "app.h"
#include <ctype.h>
#include <stdlib.h>
#include <string.h>

static const AppError ERR_INVALID_ACCOUNT_CHANGE = {CODE_INVALID_ARGUMENT,
                                                    "Invalid account change fields"};

static cJSON *items(cJSON *rows) {
    if (!rows)
        return fail(ERR_PERSIST_FAILED);
    cJSON *result = cJSON_CreateObject();
    cJSON_AddItemToObject(result, "items", rows);
    return ok(result);
}

static int valid_reason(const char *reason) {
    if (!text_ok(reason, 1, 1000))
        return 0;
    for (const unsigned char *p = (const unsigned char *)reason; *p; ++p)
        if (!isspace(*p))
            return 1;
    return 0;
}

static int valid_role(const char *role) {
    return !strcmp(role, "ADMIN") || !strcmp(role, "TEACHER") || !strcmp(role, "STUDENT");
}

static cJSON *projection(int64_t id, const char *role, int active, int changed) {
    cJSON *result = cJSON_CreateObject();
    cJSON_AddNumberToObject(result, "id", (double)id);
    cJSON_AddStringToObject(result, "role", role);
    cJSON_AddBoolToObject(result, "active", active);
    cJSON_AddBoolToObject(result, "changed", changed);
    return result;
}

static const char SQL_LIST_ACCOUNTS[] =
    "SELECT u.id,u.username,u.role,u.active,u.created_at,(SELECT count(*) FROM classes c WHERE "
    "c.owner_id=u.id) AS owned_classes,(SELECT count(*) FROM assessments x WHERE x.owner_id=u.id AND "
    "x.mode IN('HOMEWORK','ROOM')) AS owned_assessments,(SELECT count(*) FROM attempts t WHERE "
    "t.user_id=u.id AND t.status='ACTIVE') AS active_attempts FROM users u ORDER BY u.id";

static cJSON *accounts_list(App *a) {
    return items(db_all(a, SQL_LIST_ACCOUNTS, ""));
}

static const char SQL_ACCOUNT_STATE[] = "SELECT id,role,active FROM users WHERE id=?";
static const AppError ERR_ACCOUNT_NOT_FOUND = {CODE_NOT_FOUND, "Account not found"};
static const char SQL_ACTIVE_ADMIN_COUNT[] =
    "SELECT count(*) AS count FROM users WHERE role='ADMIN' AND active=1";
static const AppError ERR_LAST_ACTIVE_ADMIN = {CODE_LAST_ACTIVE_ADMIN,
                                               "The last active Admin must remain available"};
static const char SQL_ACCOUNT_DEPENDENCIES[] =
    "SELECT (SELECT count(*) FROM classes WHERE owner_id=?) + (SELECT count(*) FROM assessments WHERE "
    "owner_id=? AND mode IN('HOMEWORK','ROOM')) AS owned,(SELECT count(*) FROM attempts WHERE user_id=? "
    "AND status='ACTIVE') AS active_attempts";
static const AppError ERR_HANDOVER_REQUIRED = {
    CODE_HANDOVER_REQUIRED, "Transfer owned classes and assessments before changing the Teacher role"};
static const AppError ERR_ACTIVE_ATTEMPTS = {CODE_ACTIVE_ATTEMPTS,
                                             "Finalize active attempts before changing role"};
static const char SQL_UPDATE_ACCOUNT[] = "UPDATE users SET role=?,active=? WHERE id=?";

static cJSON *account_change(App *a, Client *c, const char *type, cJSON *data) {
    int role_change = !strcmp(type, "ACCOUNT_ROLE_SET");
    int64_t id;
    const char *reason = jstr(data, "reason"), *requested_role = jstr(data, "role");
    cJSON *requested_active = cJSON_GetObjectItemCaseSensitive(data, "active");
    if (!valid_int(data, "user_id", 1, INT32_MAX, &id) || !valid_reason(reason) ||
        (role_change ? !valid_role(requested_role) : !cJSON_IsBool(requested_active)))
        return fail(ERR_INVALID_ACCOUNT_CHANGE);
    cJSON *target = db_one(a, SQL_ACCOUNT_STATE, "i", (sqlite3_int64)id);
    if (!target)
        return a->db_failed ? fail(ERR_PERSIST_FAILED) : fail(ERR_ACCOUNT_NOT_FOUND);
    const char *old_role = jstr(target, "role");
    int old_active = jint(target, "active") != 0;
    const char *new_role = role_change ? requested_role : old_role;
    int new_active = role_change ? old_active : cJSON_IsTrue(requested_active);
    if (!strcmp(old_role, new_role) && old_active == new_active) {
        cJSON *result = projection(id, old_role, old_active, 0);
        cJSON_Delete(target);
        return ok(result);
    }
    if (old_active && !strcmp(old_role, "ADMIN") && (!new_active || strcmp(new_role, "ADMIN"))) {
        cJSON *admins = db_one(a, SQL_ACTIVE_ADMIN_COUNT, "");
        if (!admins) {
            cJSON_Delete(target);
            return fail(ERR_PERSIST_FAILED);
        }
        int last = jint(admins, "count") <= 1;
        cJSON_Delete(admins);
        if (last) {
            cJSON_Delete(target);
            return fail(ERR_LAST_ACTIVE_ADMIN);
        }
    }
    if (role_change) {
        cJSON *work = db_one(a, SQL_ACCOUNT_DEPENDENCIES, "iii", (sqlite3_int64)id, (sqlite3_int64)id,
                             (sqlite3_int64)id);
        if (!work) {
            cJSON_Delete(target);
            return fail(ERR_PERSIST_FAILED);
        }
        int handover = !strcmp(old_role, "TEACHER") && jint(work, "owned") > 0;
        int active_attempts = jint(work, "active_attempts") > 0;
        cJSON_Delete(work);
        if (handover) {
            cJSON_Delete(target);
            return fail(ERR_HANDOVER_REQUIRED);
        }
        if (active_attempts) {
            cJSON_Delete(target);
            return fail(ERR_ACTIVE_ATTEMPTS);
        }
    }
    cJSON *detail = cJSON_CreateObject();
    cJSON_AddStringToObject(detail, "reason", reason);
    cJSON_AddStringToObject(detail, "old_role", old_role);
    cJSON_AddStringToObject(detail, "new_role", new_role);
    cJSON_AddBoolToObject(detail, "old_active", old_active);
    cJSON_AddBoolToObject(detail, "new_active", new_active);
    char *serialized = cJSON_PrintUnformatted(detail);
    cJSON_Delete(detail);
    if (!serialized) {
        cJSON_Delete(target);
        return fail(ERR_PERSIST_FAILED);
    }
    if (db_run(a, SQL_UPDATE_ACCOUNT, "sii", new_role, (sqlite3_int64)new_active, (sqlite3_int64)id) !=
            SQLITE_OK ||
        db_run(a, SQL_REVOKE_USER_SESSIONS, "ii", (sqlite3_int64)time(NULL), (sqlite3_int64)id) !=
            SQLITE_OK) {
        free(serialized);
        cJSON_Delete(target);
        return fail(ERR_PERSIST_FAILED);
    }
    audit_log(a, c->user_id, type, id, serialized);
    free(serialized);
    cJSON *result = projection(id, new_role, new_active, 1);
    notify_user(a, id, role_change ? "ACCOUNT_ROLE_CHANGED" : "ACCOUNT_STATUS_CHANGED",
                cJSON_Duplicate(result, 1));
    cJSON_Delete(target);
    if (a->db_failed) {
        cJSON_Delete(result);
        return fail(ERR_PERSIST_FAILED);
    }
    return ok(result);
}

static const char SQL_SYSTEM_STATS[] =
    "SELECT (SELECT count(*) FROM users) AS users_total,(SELECT count(*) FROM users WHERE active=1) AS "
    "users_active,(SELECT count(*) FROM questions WHERE status='PENDING') AS pending_questions,(SELECT "
    "count(*) FROM classes) AS classes_total,(SELECT count(*) FROM questions) AS "
    "questions_total,(SELECT count(*) FROM assessments WHERE mode='ROOM' AND status='WAITING') AS "
    "rooms_waiting,(SELECT count(*) FROM assessments WHERE mode='ROOM' AND status='ONGOING') AS "
    "rooms_ongoing,(SELECT count(*) FROM attempts) AS attempts_total";
static const char SQL_USERS_BY_ROLE[] =
    "SELECT role,count(*) AS count FROM users GROUP BY role ORDER BY role";
static const char SQL_QUESTIONS_BY_STATUS[] =
    "SELECT status,count(*) AS count FROM questions GROUP BY status ORDER BY status";
static const char SQL_ASSESSMENTS_BY_MODE[] =
    "SELECT mode,count(*) AS count FROM assessments GROUP BY mode ORDER BY mode";

static cJSON *system_stats(App *a) {
    cJSON *result = db_one(a, SQL_SYSTEM_STATS, "");
    if (!result)
        return fail(ERR_PERSIST_FAILED);
    cJSON *roles = db_all(a, SQL_USERS_BY_ROLE, "");
    cJSON *statuses = db_all(a, SQL_QUESTIONS_BY_STATUS, "");
    cJSON *modes = db_all(a, SQL_ASSESSMENTS_BY_MODE, "");
    if (!roles || !statuses || !modes) {
        cJSON_Delete(result);
        cJSON_Delete(roles);
        cJSON_Delete(statuses);
        cJSON_Delete(modes);
        return fail(ERR_PERSIST_FAILED);
    }
    cJSON_AddItemToObject(result, "users_by_role", roles);
    cJSON_AddItemToObject(result, "questions_by_status", statuses);
    cJSON_AddItemToObject(result, "assessments_by_mode", modes);
    return ok(result);
}

static int trace_filter_valid(cJSON *data, const char *key) {
    if (!cJSON_HasObjectItem(data, key))
        return 1;
    const char *value = jstr(data, key);
    return text_ok(value, 1, 64) &&
           strspn(value, "ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789") == strlen(value);
}

#define TRACE_WHERE                                                                                     \
    " FROM request_traces WHERE (?1='' OR command=?1) AND (?2='' OR result=?2)"                         \
    " AND (?3=-1 OR user_id=?3) AND (?4=0 OR id=?4)"

static const AppError ERR_INVALID_TRACE_FILTER = {CODE_INVALID_ARGUMENT,
                                                  "Invalid trace filters or limit (1-200)"};
static const char SQL_TRACE_SUMMARY[] =
    "SELECT count(*) AS total, count(CASE WHEN result!='OK' THEN 1 END) AS "
    "errors,coalesce(round(avg(duration_ms),2),0) AS avg_duration_ms,coalesce(max(duration_ms),0) AS "
    "max_duration_ms" TRACE_WHERE;
static const char SQL_LIST_TRACES[] =
    "SELECT id,user_id,command,request_id,result,duration_ms,created_at" TRACE_WHERE
    " ORDER BY id DESC LIMIT ?5";

static cJSON *traces_list(App *a, cJSON *data) {
    int64_t user = -1, trace = 0, limit = 100;
    if (!trace_filter_valid(data, "command") || !trace_filter_valid(data, "result") ||
        (cJSON_HasObjectItem(data, "limit") && !valid_int(data, "limit", 1, 200, &limit)) ||
        (cJSON_HasObjectItem(data, "user_id") &&
         !valid_int(data, "user_id", 0, 9007199254740991LL, &user)) ||
        (cJSON_HasObjectItem(data, "trace_id") &&
         !valid_int(data, "trace_id", 1, 9007199254740991LL, &trace)))
        return fail(ERR_INVALID_TRACE_FILTER);
    const char *command = jstr(data, "command"), *result = jstr(data, "result");
    cJSON *stats =
        db_one(a, SQL_TRACE_SUMMARY, "ssii", command, result, (sqlite3_int64)user, (sqlite3_int64)trace);
    if (!stats)
        return fail(ERR_PERSIST_FAILED);
    cJSON *rows = db_all(a, SQL_LIST_TRACES, "ssiii", command, result, (sqlite3_int64)user,
                         (sqlite3_int64)trace, (sqlite3_int64)limit);
    if (!rows) {
        cJSON_Delete(stats);
        return fail(ERR_PERSIST_FAILED);
    }
    cJSON_AddItemToObject(stats, "items", rows);
    return ok(stats);
}

static const AppError ERR_ADMIN_REQUIRED = {CODE_FORBIDDEN, "Admin required"};
static const char SQL_LIST_AUDIT[] =
    "SELECT x.id,x.actor_id,u.username AS actor_username,x.action,x.resource_id,x.detail,x.created_at "
    "FROM audit x LEFT JOIN users u ON u.id=x.actor_id ORDER BY x.id DESC LIMIT 100";

cJSON *handle_admin(App *a, Client *c, const char *type, cJSON *data) {
    if (strcmp(type, "ACCOUNTS_LIST") && strcmp(type, "ACCOUNT_ROLE_SET") &&
        strcmp(type, "ACCOUNT_ACTIVE_SET") && strcmp(type, "SYSTEM_STATS") &&
        strcmp(type, "AUDIT_LIST") && strcmp(type, "TRACES_LIST"))
        return NULL;
    if (strcmp(c->role, "ADMIN"))
        return fail(ERR_ADMIN_REQUIRED);
    if (!strcmp(type, "ACCOUNTS_LIST"))
        return accounts_list(a);
    if (!strcmp(type, "ACCOUNT_ROLE_SET") || !strcmp(type, "ACCOUNT_ACTIVE_SET"))
        return account_change(a, c, type, data);
    if (!strcmp(type, "SYSTEM_STATS"))
        return system_stats(a);
    if (!strcmp(type, "TRACES_LIST"))
        return traces_list(a, data);
    return items(db_all(a, SQL_LIST_AUDIT, ""));
}
