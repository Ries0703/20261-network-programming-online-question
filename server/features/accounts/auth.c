#include "app.h"
#include <sodium.h>
#include <string.h>
#include <stdlib.h>
#include <ctype.h>
#include <stdio.h>

static cJSON *user_json(cJSON *row) {
    cJSON *u = cJSON_CreateObject();
    cJSON_AddNumberToObject(u, "id", (double)jint(row, "id"));
    cJSON_AddStringToObject(u, "username", jstr(row, "username"));
    cJSON_AddStringToObject(u, "role", jstr(row, "role"));
    return u;
}

static void token_hash(const char *token, char hex[65]) {
    unsigned char hash[32];
    crypto_generichash(hash, sizeof hash, (const unsigned char *)token, strlen(token), NULL, 0);
    sodium_bin2hex(hex, 65, hash, sizeof hash);
}

static const char SQL_CREATE_SESSION[] =
    "INSERT INTO sessions(user_id,token_hash,expires_at) VALUES(?,?,?)";
static const AppError ERR_SESSION_CREATE_FAILED = {CODE_INTERNAL, "Could not create session"};
static const char MSG_SESSION_REPLACED[] = "Previous editing session replaced";

// Login và resume đều cấp token mới. Phiên cũ hết quyền ghi ngay khi giao dịch commit.
static cJSON *new_session(App *a, Client *c, cJSON *user) {
    char token[65], hash[65];
    unsigned char random[32];
    randombytes_buf(random, sizeof random);
    sodium_bin2hex(token, sizeof token, random, sizeof random);
    token_hash(token, hash);
    int64_t uid = jint(user, "id"), now = time(NULL), expires = now + 8 * 60 * 60;
    if (db_run(a, SQL_REVOKE_USER_SESSIONS, "ii", (sqlite3_int64)now, (sqlite3_int64)uid) != SQLITE_OK ||
        db_run(a, SQL_CREATE_SESSION, "isi", (sqlite3_int64)uid, hash, (sqlite3_int64)expires) !=
            SQLITE_OK)
        return fail(ERR_SESSION_CREATE_FAILED);
    c->user_id = (int)uid;
    snprintf(c->username, sizeof c->username, "%s", jstr(user, "username"));
    snprintf(c->role, sizeof c->role, "%s", jstr(user, "role"));
    snprintf(c->token_hash, sizeof c->token_hash, "%s", hash);
    c->expires_at = expires;
    cJSON *result = cJSON_CreateObject();
    cJSON_AddItemToObject(result, "user", user_json(user));
    cJSON_AddStringToObject(result, "token", token);
    cJSON_AddNumberToObject(result, "expires_at", (double)expires);
    audit_log(a, uid, "SESSION_STARTED", uid, MSG_SESSION_REPLACED);
    sodium_memzero(random, sizeof random);
    return ok(result);
}

static const AppError ERR_INVALID_CREDENTIAL_LENGTH = {
    CODE_INVALID_ARGUMENT, "Username needs 3-32 characters; password needs 8-128"};
static const AppError ERR_INVALID_USERNAME = {
    CODE_INVALID_ARGUMENT, "Username may contain letters, numbers, underscore or hyphen"};
static const char SQL_FIND_USERNAME[] = "SELECT id FROM users WHERE username=?";
static const AppError ERR_USERNAME_TAKEN = {CODE_CONFLICT, "Username already exists"};
static const AppError ERR_PASSWORD_HASH_FAILED = {CODE_INTERNAL, "Password hashing failed"};
static const char SQL_REGISTER_STUDENT[] =
    "INSERT INTO users(username,password_hash,role,created_at) VALUES(?,?,'STUDENT',?)";
static const AppError ERR_REGISTRATION_FAILED = {CODE_INTERNAL, "Could not register account"};
static const char MSG_STUDENT_REGISTERED[] = "Student self-registration";
static const AppError ERR_INVALID_CREDENTIALS = {CODE_INVALID_CREDENTIALS,
                                                 "Invalid username or password"};
static const char SQL_LOGIN_ACCOUNT[] =
    "SELECT id,username,role,password_hash,active FROM users WHERE username=?";
static const char SQL_FALLBACK_PASSWORD_HASH[] = "SELECT password_hash FROM users WHERE id=1";
static const AppError ERR_INVALID_SESSION = {CODE_UNAUTHENTICATED, "Session is not valid"};
static const char SQL_RESUMABLE_SESSION[] =
    "SELECT u.id,u.username,u.role FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? "
    "AND s.ended_at IS NULL AND s.expires_at>? AND u.active=1";
static const AppError ERR_INVALID_PASSWORD_CHANGE = {
    CODE_INVALID_ARGUMENT, "Provide the current password and a different new password of 8-128 bytes"};
static const char SQL_CURRENT_PASSWORD_HASH[] =
    "SELECT password_hash FROM users WHERE id=? AND active=1";
static const AppError ERR_WRONG_CURRENT_PASSWORD = {CODE_INVALID_CREDENTIALS,
                                                    "Incorrect current password"};
static const char SQL_CHANGE_PASSWORD[] = "UPDATE users SET password_hash=? WHERE id=?";
static const AppError ERR_PASSWORD_CHANGE_FAILED = {CODE_INTERNAL, "Password change failed"};
static const char MSG_PASSWORD_CHANGED[] = "Password changed and sessions revoked";
static const char SQL_END_SESSION[] =
    "UPDATE sessions SET ended_at=? WHERE token_hash=? AND ended_at IS NULL";
static const AppError ERR_LOGOUT_FAILED = {CODE_INTERNAL, "Logout failed"};
static const char SQL_USER_PROFILE[] = "SELECT id,username,role FROM users WHERE id=?";
static const AppError ERR_ACCOUNT_UNAVAILABLE = {CODE_UNAUTHENTICATED, "Account unavailable"};
static const AppError ERR_USER_LOOKUP_DENIED = {CODE_FORBIDDEN, "Teacher or Admin required"};
static const char SQL_LIST_ACTIVE_STUDENTS[] =
    "SELECT id,username,role FROM users WHERE role='STUDENT' AND active=1 ORDER BY username";
static const char SQL_LIST_NOTIFICATIONS[] =
    "SELECT id,event,data_json,created_at FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100";

cJSON *handle_auth(App *a, Client *c, const char *type, cJSON *data) {
    if (!strcmp(type, "PING") || !strcmp(type, "HEALTH")) {
        cJSON *d = cJSON_CreateObject();
        cJSON_AddBoolToObject(d, "pong", 1);
        cJSON_AddNumberToObject(d, "server_time", (double)time(NULL));
        return ok(d);
    }
    if (!strcmp(type, "REGISTER")) {
        const char *name = jstr(data, "username"), *password = jstr(data, "password");
        if (!text_ok(name, 3, 32) || !text_ok(password, 8, 128))
            return fail(ERR_INVALID_CREDENTIAL_LENGTH);
        for (size_t i = 0; name[i]; i++)
            if (!isalnum((unsigned char)name[i]) && name[i] != '_' && name[i] != '-')
                return fail(ERR_INVALID_USERNAME);
        cJSON *existing = db_one(a, SQL_FIND_USERNAME, "s", name);
        if (existing) {
            cJSON_Delete(existing);
            return fail(ERR_USERNAME_TAKEN);
        }
        char hash[crypto_pwhash_STRBYTES];
        if (crypto_pwhash_str(hash, password, strlen(password), crypto_pwhash_OPSLIMIT_INTERACTIVE,
                              crypto_pwhash_MEMLIMIT_INTERACTIVE))
            return fail(ERR_PASSWORD_HASH_FAILED);
        int rc = db_run(a, SQL_REGISTER_STUDENT, "ssi", name, hash, (sqlite3_int64)time(NULL));
        sodium_memzero(hash, sizeof hash);
        if (rc != SQLITE_OK)
            return fail(ERR_REGISTRATION_FAILED);
        int64_t id = sqlite3_last_insert_rowid(a->db);
        audit_log(a, id, "REGISTER", id, MSG_STUDENT_REGISTERED);
        cJSON *d = cJSON_CreateObject();
        cJSON_AddNumberToObject(d, "id", (double)id);
        return ok(d);
    }
    if (!strcmp(type, "LOGIN")) {
        const char *name = jstr(data, "username"), *password = jstr(data, "password");
        if (!text_ok(name, 3, 32) || !text_ok(password, 1, 128))
            return fail(ERR_INVALID_CREDENTIALS);
        cJSON *row = db_one(a, SQL_LOGIN_ACCOUNT, "s", name);
        cJSON *dummy = NULL;
        if (!row)
            dummy = db_one(a, SQL_FALLBACK_PASSWORD_HASH, "");
        const char *hash = jstr(row ? row : dummy, "password_hash");
        int valid = *hash && crypto_pwhash_str_verify(hash, password, strlen(password)) == 0;
        cJSON_Delete(dummy);
        if (!row || !valid || !jint(row, "active")) {
            cJSON_Delete(row);
            return fail(ERR_INVALID_CREDENTIALS);
        }
        cJSON *result = new_session(a, c, row);
        cJSON_Delete(row);
        return result;
    }
    if (!strcmp(type, "AUTH_RESUME")) {
        const char *token = jstr(data, "token");
        if (strlen(token) != 64)
            return fail(ERR_INVALID_SESSION);
        char hash[65];
        token_hash(token, hash);
        cJSON *row = db_one(a, SQL_RESUMABLE_SESSION, "si", hash, (sqlite3_int64)time(NULL));
        if (!row)
            return fail(ERR_SESSION_EXPIRED);
        cJSON *result = new_session(a, c, row);
        cJSON_Delete(row);
        return result;
    }
    if (!strcmp(type, "CHANGE_PASSWORD")) {
        const char *current = jstr(data, "current_password"), *next = jstr(data, "new_password");
        if (!text_ok(current, 1, 128) || !text_ok(next, 8, 128) || !strcmp(current, next))
            return fail(ERR_INVALID_PASSWORD_CHANGE);
        sqlite3_int64 uid = c->user_id;
        cJSON *row = db_one(a, SQL_CURRENT_PASSWORD_HASH, "i", uid);
        int valid =
            row && crypto_pwhash_str_verify(jstr(row, "password_hash"), current, strlen(current)) == 0;
        cJSON_Delete(row);
        if (!valid)
            return fail(ERR_WRONG_CURRENT_PASSWORD);
        char hash[crypto_pwhash_STRBYTES];
        if (crypto_pwhash_str(hash, next, strlen(next), crypto_pwhash_OPSLIMIT_INTERACTIVE,
                              crypto_pwhash_MEMLIMIT_INTERACTIVE))
            return fail(ERR_PASSWORD_HASH_FAILED);
        int rc = db_run(a, SQL_CHANGE_PASSWORD, "si", hash, uid);
        sodium_memzero(hash, sizeof hash);
        if (rc != SQLITE_OK ||
            db_run(a, SQL_REVOKE_USER_SESSIONS, "ii", (sqlite3_int64)time(NULL), uid) != SQLITE_OK)
            return fail(ERR_PASSWORD_CHANGE_FAILED);
        audit_log(a, uid, "CHANGE_PASSWORD", uid, MSG_PASSWORD_CHANGED);
        if (a->db_failed)
            return fail(ERR_PASSWORD_CHANGE_FAILED);
        c->user_id = 0;
        c->role[0] = 0;
        c->username[0] = 0;
        c->token_hash[0] = 0;
        c->expires_at = 0;
        return ok(NULL);
    }
    if (!strcmp(type, "LOGOUT")) {
        if (db_run(a, SQL_END_SESSION, "is", (sqlite3_int64)time(NULL), c->token_hash) != SQLITE_OK)
            return fail(ERR_LOGOUT_FAILED);
        c->user_id = 0;
        c->role[0] = 0;
        c->token_hash[0] = 0;
        return ok(NULL);
    }
    if (!strcmp(type, "WHOAMI")) {
        cJSON *row = db_one(a, SQL_USER_PROFILE, "i", (sqlite3_int64)c->user_id);
        if (!row)
            return fail(ERR_ACCOUNT_UNAVAILABLE);
        cJSON *d = cJSON_CreateObject();
        cJSON_AddItemToObject(d, "user", user_json(row));
        cJSON_Delete(row);
        return ok(d);
    }
    if (!strcmp(type, "USERS_LIST")) {
        if (strcmp(c->role, "ADMIN") && strcmp(c->role, "TEACHER"))
            return fail(ERR_USER_LOOKUP_DENIED);
        cJSON *d = cJSON_CreateObject();
        cJSON_AddItemToObject(d, "items", db_all(a, SQL_LIST_ACTIVE_STUDENTS, ""));
        return ok(d);
    }
    if (!strcmp(type, "NOTIFICATIONS_LIST")) {
        cJSON *list = db_all(a, SQL_LIST_NOTIFICATIONS, "i", (sqlite3_int64)c->user_id);
        cJSON *row;
        cJSON_ArrayForEach(row, list) {
            cJSON *payload = cJSON_Parse(jstr(row, "data_json"));
            cJSON_AddItemToObject(row, "data", payload ? payload : cJSON_CreateObject());
            cJSON_DeleteItemFromObject(row, "data_json");
        }
        cJSON *d = cJSON_CreateObject();
        cJSON_AddItemToObject(d, "items", list);
        return ok(d);
    }
    return NULL;
}
