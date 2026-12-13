#define _POSIX_C_SOURCE 200809L
#include "app.h"
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <sys/stat.h>

const char SQL_REVOKE_USER_SESSIONS[] =
    "UPDATE sessions SET ended_at=? WHERE user_id=? AND ended_at IS NULL";
const char SQL_APPROVED_TOPIC[] = "SELECT id FROM topics WHERE id=? AND status='APPROVED'";
const char SQL_ACTIVE_STUDENT[] = "SELECT id FROM users WHERE id=? AND role='STUDENT' AND active=1";

const char *jstr(const cJSON *o, const char *key) {
    cJSON *v = cJSON_GetObjectItemCaseSensitive(o, key);
    return cJSON_IsString(v) ? v->valuestring : "";
}
int64_t jint(const cJSON *o, const char *key) {
    cJSON *v = cJSON_GetObjectItemCaseSensitive(o, key);
    return cJSON_IsNumber(v) ? (int64_t)v->valuedouble : 0;
}
int jbool(const cJSON *o, const char *key) {
    return cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(o, key));
}
int valid_int(const cJSON *o, const char *key, int64_t min, int64_t max, int64_t *out) {
    cJSON *v = cJSON_GetObjectItemCaseSensitive(o, key);
    if (!cJSON_IsNumber(v) || !isfinite(v->valuedouble) || v->valuedouble < (double)min ||
        v->valuedouble > (double)max || floor(v->valuedouble) != v->valuedouble)
        return 0;
    if (out)
        *out = (int64_t)v->valuedouble;
    return 1;
}
int text_ok(const char *s, size_t min, size_t max) {
    size_t n = s ? strlen(s) : 0;
    if (n < min || n > max)
        return 0;
    for (size_t i = 0; i < n; i++)
        if ((unsigned char)s[i] < 32 && s[i] != '\n' && s[i] != '\t')
            return 0;
    return 1;
}

cJSON *ok(cJSON *data) {
    cJSON *o = cJSON_CreateObject();
    cJSON_AddBoolToObject(o, "ok", 1);
    cJSON_AddItemToObject(o, "data", data ? data : cJSON_CreateObject());
    return o;
}

static const char MSG_DB_PREPARE_FAILED[] = "Database prepare failed: %s\n";

// Mỗi ký tự ứng với một dấu ? trong SQL. Dùng sqlite3_int64 cho i và chuỗi cho s.
static sqlite3_stmt *prepare(App *a, const char *sql, const char *types, va_list args) {
    sqlite3_stmt *st = NULL;
    if (sqlite3_prepare_v2(a->db, sql, -1, &st, NULL) != SQLITE_OK) {
        a->db_failed = 1;
        fprintf(stderr, MSG_DB_PREPARE_FAILED, sqlite3_errmsg(a->db));
        return NULL;
    }
    for (int i = 0; types && types[i]; i++) {
        int rc;
        if (types[i] == 'i')
            rc = sqlite3_bind_int64(st, i + 1, va_arg(args, sqlite3_int64));
        else if (types[i] == 's') {
            const char *s = va_arg(args, const char *);
            rc = sqlite3_bind_text(st, i + 1, s ? s : "", -1, SQLITE_TRANSIENT);
        } else
            rc = sqlite3_bind_null(st, i + 1);
        if (rc != SQLITE_OK) {
            a->db_failed = 1;
            sqlite3_finalize(st);
            return NULL;
        }
    }
    return st;
}

static const char MSG_DB_READ_FAILED[] = "Database read failed: %s\n";

static cJSON *rows(App *a, const char *sql, const char *types, va_list args) {
    sqlite3_stmt *st = prepare(a, sql, types, args);
    if (!st)
        return NULL;
    cJSON *list = cJSON_CreateArray();
    int rc;
    while ((rc = sqlite3_step(st)) == SQLITE_ROW) {
        cJSON *row = cJSON_CreateObject();
        for (int i = 0; i < sqlite3_column_count(st); i++) {
            const char *key = sqlite3_column_name(st, i);
            switch (sqlite3_column_type(st, i)) {
            case SQLITE_INTEGER:
                cJSON_AddNumberToObject(row, key, (double)sqlite3_column_int64(st, i));
                break;
            case SQLITE_FLOAT:
                cJSON_AddNumberToObject(row, key, sqlite3_column_double(st, i));
                break;
            case SQLITE_NULL:
                cJSON_AddNullToObject(row, key);
                break;
            default:
                cJSON_AddStringToObject(row, key, (const char *)sqlite3_column_text(st, i));
            }
        }
        cJSON_AddItemToArray(list, row);
    }
    if (rc != SQLITE_DONE) {
        a->db_failed = 1;
        fprintf(stderr, MSG_DB_READ_FAILED, sqlite3_errmsg(a->db));
        cJSON_Delete(list);
        list = NULL;
    }
    sqlite3_finalize(st);
    return list;
}

cJSON *db_all(App *a, const char *sql, const char *types, ...) {
    va_list args;
    va_start(args, types);
    cJSON *r = rows(a, sql, types, args);
    va_end(args);
    return r;
}

cJSON *db_one(App *a, const char *sql, const char *types, ...) {
    va_list args;
    va_start(args, types);
    cJSON *r = rows(a, sql, types, args);
    va_end(args);
    if (!r)
        return NULL;
    cJSON *first = cJSON_DetachItemFromArray(r, 0);
    cJSON_Delete(r);
    return first;
}

static const char MSG_DB_WRITE_FAILED[] = "Database write failed: %s\n";

int db_run(App *a, const char *sql, const char *types, ...) {
    va_list args;
    va_start(args, types);
    sqlite3_stmt *st = prepare(a, sql, types, args);
    va_end(args);
    if (!st)
        return SQLITE_ERROR;
    int rc = sqlite3_step(st);
    if (rc != SQLITE_DONE) {
        a->db_failed = 1;
        fprintf(stderr, MSG_DB_WRITE_FAILED, sqlite3_errmsg(a->db));
    }
    sqlite3_finalize(st);
    return rc == SQLITE_DONE ? SQLITE_OK : rc;
}

static const char SQL_INSERT_NOTIFICATION[] =
    "INSERT INTO notifications(user_id,event,data_json,created_at) VALUES(?,?,?,?)";

void notify_user(App *a, int64_t user_id, const char *event, cJSON *data) {
    if (!data)
        data = cJSON_CreateObject();
    char *json = cJSON_PrintUnformatted(data);
    db_run(a, SQL_INSERT_NOTIFICATION, "issi", (sqlite3_int64)user_id, event, json ? json : "{}",
           (sqlite3_int64)time(NULL));
    free(json);
    cJSON_Delete(data);
}

static const char SQL_INSERT_AUDIT[] =
    "INSERT INTO audit(actor_id,action,resource_id,detail,created_at) VALUES(?,?,?,?,?)";

void audit_log(App *a, int64_t actor_id, const char *action, int64_t resource_id, const char *detail) {
    db_run(a, SQL_INSERT_AUDIT, "isisi", (sqlite3_int64)actor_id, action, (sqlite3_int64)resource_id,
           detail, (sqlite3_int64)time(NULL));
}

static const char MSG_SCHEMA_MISSING[] = "Run the server from the project directory (schema missing).\n";
static const char MSG_SCHEMA_INIT_FAILED[] = "Schema initialization failed: %s\n";

int db_init(App *a, const char *filename) {
    if (sqlite3_open_v2(filename, &a->db,
                        SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE | SQLITE_OPEN_FULLMUTEX,
                        NULL) != SQLITE_OK)
        return 0;
    chmod(filename, 0600);
    sqlite3_busy_timeout(a->db, 5000);
    FILE *f = fopen("server/app-schema.sql", "rb");
    if (!f) {
        fprintf(stderr, MSG_SCHEMA_MISSING);
        return 0;
    }
    if (fseek(f, 0, SEEK_END)) {
        fclose(f);
        return 0;
    }
    long len = ftell(f);
    rewind(f);
    if (len <= 0 || len > 1024 * 1024) {
        fclose(f);
        return 0;
    }
    char *sql = calloc((size_t)len + 1, 1);
    if (!sql) {
        fclose(f);
        return 0;
    }
    size_t got = fread(sql, 1, (size_t)len, f);
    fclose(f);
    int rc = got == (size_t)len ? sqlite3_exec(a->db, sql, NULL, NULL, NULL) : SQLITE_ERROR;
    free(sql);
    if (rc != SQLITE_OK) {
        fprintf(stderr, MSG_SCHEMA_INIT_FAILED, sqlite3_errmsg(a->db));
        return 0;
    }
    return 1;
}
