#include "handlers.h"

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
        (has_field(d, "description") &&
         (!string_field(d, "description") || !text_ok(description, 0, 2000))) ||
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
        return list_response(db_all(a, SQL_TEACHER_CLASSES, "i", (sqlite3_int64)c->user_id));
    if (!is_role(c, "STUDENT"))
        return fail(ERR_MANAGEMENT_DENIED);
    return list_response(db_all(a, SQL_STUDENT_CLASSES, "i", (sqlite3_int64)c->user_id));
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
        (has_field(d, "code") && (!string_field(d, "code") || !text_ok(code, 0, 64))))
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
        return list_response(db_all(a, SQL_LIST_CLASS_MEMBERS, "i", (sqlite3_int64)class_id));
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
        if (has_field(d, "user_id"))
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

cJSON *handle_classes(App *a, Client *c, const char *type, cJSON *data) {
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
    return NULL;
}
