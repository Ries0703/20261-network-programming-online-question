#include "handlers.h"

static const char SQL_GENERATE_ROOM_CODE[] = "SELECT lower(hex(randomblob(6))) AS code";
static const char SQL_CREATE_ROOM[] =
    "INSERT INTO "
    "assessments(mode,title,owner_id,class_id,question_count,duration_seconds,opens_at,quota,grade_"
    "policy,release_policy,topic_id,difficulty,privacy,access_code,capacity,status,created_at) "
    "VALUES('ROOM',?,?,NULLIF(?,0),?,?,?,1,'FIRST','AFTER_CLOSE',NULLIF(?,0),NULLIF(?,''),?,?,?,'"
    "WAITING',?)";
static const AppError ERR_ROOM_CREATE_FAILED = {CODE_INTERNAL_ERROR, "Could not create room"};
static const AppError ERR_FILTER_SAVE_FAILED = {CODE_INTERNAL_ERROR, "Could not save filters"};

static cJSON *room_create(App *a, Client *c, cJSON *d) {
    int64_t count, duration, capacity, topic, cls = 0;
    const char *difficulty, *title = jstr(d, "title"), *privacy = jstr(d, "privacy"),
                            *code = jstr(d, "access_code");
    if (!text_ok(title, 1, 200) || !valid_int(d, "question_count", 1, 100, &count) ||
        !valid_int(d, "duration_seconds", 1, 7200, &duration) ||
        !valid_int(d, "capacity", 1, 100, &capacity) || !filters(d, &topic, &difficulty) ||
        (!eq(privacy, "PUBLIC") && !eq(privacy, "PRIVATE") && !eq(privacy, "RESTRICTED")))
        return fail(ERR_INVALID_INPUT);
    cJSON *v = cJSON_GetObjectItemCaseSensitive(d, "class_id");
    if (v && !cJSON_IsNull(v) && !valid_int(d, "class_id", 1, INT_MAX, &cls))
        return fail(ERR_INVALID_INPUT);
    if (cls) {
        if (!teacher(c) || !row_exists(a, SQL_OWNS_CLASS, cls, c->user_id))
            return fail(ERR_ACCESS_DENIED);
    } else if (eq(privacy, "RESTRICTED"))
        return fail(ERR_INVALID_INPUT);
    if (cJSON_HasObjectItem(d, "access_code") && !text_ok(code, 1, 64))
        return fail(ERR_INVALID_INPUT);
    if (!selection_valid(a, d, count))
        return fail(ERR_INVALID_INPUT);
    if (!cJSON_HasObjectItem(d, "selection")) {
        cJSON *sample = select_paper(a, d, count, topic, difficulty);
        int available = cJSON_GetArraySize(sample);
        cJSON_Delete(sample);
        if (available != count)
            return fail(ERR_INSUFFICIENT_QUESTIONS);
    }
    cJSON *random = db_one(a, SQL_GENERATE_ROOM_CODE, "");
    const char *selected = *code ? code : jstr(random, "code");
    int rc = db_run(a, SQL_CREATE_ROOM, "siiiiiisssii", title, I(c->user_id), I(cls), I(count),
                    I(duration), I(clock_now(c)), I(topic), difficulty ? difficulty : "", privacy,
                    selected, I(capacity), I(clock_now(c)));
    cJSON *out = object();
    int64_t id = sqlite3_last_insert_rowid(a->db);
    num(out, "id", id);
    num(out, "assessment_id", id);
    cJSON_AddStringToObject(out, "access_code", selected);
    cJSON_Delete(random);
    if (rc != SQLITE_OK) {
        cJSON_Delete(out);
        return fail(ERR_ROOM_CREATE_FAILED);
    }
    if (!selection_save(a, id, d)) {
        cJSON_Delete(out);
        return fail(ERR_FILTER_SAVE_FAILED);
    }
    audit_log(a, c->user_id, "ROOM_CREATE", id, privacy);
    return ok(out);
}

static int room_allowed(App *a, Client *c, cJSON *s) {
    int64_t cls = jint(s, "class_id");
    return !cls || jint(s, "owner_id") == c->user_id || class_member(a, cls, c->user_id);
}

static const AppError ERR_ROOM_CLOSED = {CODE_ROOM_CLOSED, "Room roster is closed"};
static const char SQL_ROOM_SIZE[] = "SELECT COUNT(*) AS n FROM room_members WHERE assessment_id=?";
static const AppError ERR_ROOM_FULL = {CODE_ROOM_FULL, "Room is full"};
static const char SQL_JOIN_ROOM[] =
    "INSERT INTO room_members(assessment_id,user_id,joined_at) VALUES(?,?,?)";
static const AppError ERR_ROOM_JOIN_FAILED = {CODE_INTERNAL_ERROR, "Could not join room"};

static cJSON *room_join(App *a, Client *c, cJSON *d, cJSON *s) {
    int64_t id = jint(s, "id");
    if (!room_allowed(a, c, s))
        return fail(ERR_ACCESS_DENIED);
    if (member(a, id, c->user_id)) {
        cJSON *out = object();
        num(out, "assessment_id", id);
        cJSON_AddBoolToObject(out, "joined", 1);
        return ok(out);
    }
    if (!eq(jstr(s, "status"), "WAITING"))
        return fail(ERR_ROOM_CLOSED);
    if (eq(jstr(s, "privacy"), "PRIVATE") && !eq(jstr(d, "access_code"), jstr(s, "access_code")))
        return fail(ERR_ACCESS_DENIED);
    cJSON *n = db_one(a, SQL_ROOM_SIZE, "i", I(id));
    int full = jint(n, "n") >= jint(s, "capacity");
    cJSON_Delete(n);
    if (full)
        return fail(ERR_ROOM_FULL);
    if (db_run(a, SQL_JOIN_ROOM, "iii", I(id), I(c->user_id), I(clock_now(c))) != SQLITE_OK)
        return fail(ERR_ROOM_JOIN_FAILED);
    audit_log(a, c->user_id, "ROOM_JOIN", id, "JOINED");
    cJSON *count = db_one(a, SQL_ROOM_SIZE, "i", I(id));
    cJSON *listeners = db_all(a, SQL_ROOM_AUDIENCE, "ii", I(id), I(id)), *listener;
    cJSON_ArrayForEach(listener, listeners) {
        cJSON *event = object();
        num(event, "assessment_id", id);
        num(event, "member_count", jint(count, "n"));
        notify_user(a, jint(listener, "user_id"), "ROOM_MEMBER_JOINED", event);
    }
    cJSON_Delete(count);
    cJSON_Delete(listeners);
    cJSON *out = object();
    num(out, "assessment_id", id);
    cJSON_AddBoolToObject(out, "joined", 1);
    return ok(out);
}

static const AppError ERR_ROOM_NOT_WAITING = {CODE_INVALID_STATE, "Room is no longer waiting"};
static const char SQL_ORDERED_ROSTER[] =
    "SELECT user_id FROM room_members WHERE assessment_id=? ORDER BY user_id";
static const AppError ERR_EMPTY_ROOM = {CODE_EMPTY_ROOM, "At least one participant is required"};
static const AppError ERR_INELIGIBLE_STUDENT = {
    CODE_INELIGIBLE_MEMBER,
    "A joined account is no longer an active Student; rebuild the eligible roster before starting"};
static const AppError ERR_INELIGIBLE_CLASS_MEMBER = {CODE_INELIGIBLE_MEMBER,
                                                     "Participant no longer belongs to the class"};
static const char SQL_START_ROOM[] =
    "UPDATE assessments SET status='ONGOING',started_at=?,deadline_at=? WHERE id=?";

// Quyền vào lớp có thể đã thay đổi từ lúc Join. Kiểm tra lại cả danh sách trước khi phát đề.
static cJSON *room_start(App *a, Client *c, cJSON *s) {
    int64_t id = jint(s, "id");
    if (jint(s, "owner_id") != c->user_id)
        return fail(ERR_ACCESS_DENIED);
    if (!eq(jstr(s, "status"), "WAITING"))
        return fail(ERR_ROOM_NOT_WAITING);
    cJSON *roster = db_all(a, SQL_ORDERED_ROSTER, "i", I(id));
    if (!cJSON_GetArraySize(roster)) {
        cJSON_Delete(roster);
        return fail(ERR_EMPTY_ROOM);
    }
    cJSON *r;
    cJSON_ArrayForEach(r, roster) {
        cJSON *eligible = db_one(a, SQL_ACTIVE_STUDENT, "i", I(jint(r, "user_id")));
        if (!eligible) {
            cJSON_Delete(roster);
            return fail(ERR_INELIGIBLE_STUDENT);
        }
        cJSON_Delete(eligible);
        if (jint(s, "class_id") && jint(r, "user_id") != jint(s, "owner_id") &&
            !class_member(a, jint(s, "class_id"), jint(r, "user_id"))) {
            cJSON_Delete(roster);
            return fail(ERR_INELIGIBLE_CLASS_MEMBER);
        }
    }
    // Rút đề một lần trước vòng lặp để cả phòng nhận cùng thứ tự câu.
    cJSON *questions = NULL, *err = stored_paper(a, s, &questions);
    if (err) {
        cJSON_Delete(roster);
        return err;
    }
    if (cJSON_GetArraySize(questions) != jint(s, "question_count")) {
        cJSON_Delete(questions);
        cJSON_Delete(roster);
        return fail(ERR_INSUFFICIENT_QUESTIONS);
    }
    int64_t now = clock_now(c), deadline = now + jint(s, "duration_seconds");
    db_run(a, SQL_START_ROOM, "iii", I(now), I(deadline), I(id));
    cJSON_ArrayForEach(r, roster) {
        int64_t attempt_id = new_attempt(a, id, jint(r, "user_id"), 1, now, deadline, questions);
        if (!attempt_id) {
            cJSON_Delete(questions);
            cJSON_Delete(roster);
            return fail(ERR_ATTEMPT_CREATE_FAILED);
        }
        cJSON *event = object();
        num(event, "assessment_id", id);
        num(event, "attempt_id", attempt_id);
        num(event, "deadline_at", deadline);
        notify_user(a, jint(r, "user_id"), "ROOM_STARTED", event);
    }
    audit_log(a, c->user_id, "ROOM_START", id, "ONGOING");
    cJSON_Delete(questions);
    cJSON_Delete(roster);
    cJSON *out = object();
    num(out, "assessment_id", id);
    num(out, "deadline_at", deadline);
    return ok(out);
}

static const AppError ERR_ROOM_NOT_STARTED = {CODE_INVALID_STATE, "Room has not started"};
static const char SQL_ACTIVE_ROOM_ATTEMPTS[] =
    "SELECT id FROM attempts WHERE assessment_id=? AND status='ACTIVE'";
static const char SQL_END_ROOM[] = "UPDATE assessments SET status='FINISHED',deadline_at=? WHERE id=?";
static const char SQL_ROOM_MEMBERS[] = "SELECT user_id FROM room_members WHERE assessment_id=?";

static cJSON *room_end(App *a, Client *c, cJSON *s) {
    int64_t id = jint(s, "id");
    if (jint(s, "owner_id") != c->user_id)
        return fail(ERR_ACCESS_DENIED);
    if (eq(jstr(s, "status"), "FINISHED")) {
        cJSON *out = object();
        num(out, "assessment_id", id);
        return ok(out);
    }
    if (!eq(jstr(s, "status"), "ONGOING"))
        return fail(ERR_ROOM_NOT_STARTED);
    cJSON *rows = db_all(a, SQL_ACTIVE_ROOM_ATTEMPTS, "i", I(id)), *r;
    cJSON_ArrayForEach(r, rows) finalize(a, jint(r, "id"), "OWNER_ENDED", clock_now(c));
    cJSON_Delete(rows);
    db_run(a, SQL_END_ROOM, "ii", I(clock_now(c)), I(id));
    audit_log(a, c->user_id, "ROOM_END", id, "OWNER_ENDED");
    room_finished(a, id);
    rows = db_all(a, SQL_ROOM_MEMBERS, "i", I(id));
    cJSON_ArrayForEach(r, rows) {
        cJSON *event = object();
        num(event, "assessment_id", id);
        notify_user(a, jint(r, "user_id"), "ROOM_ENDED", event);
    }
    cJSON_Delete(rows);
    cJSON *out = object();
    num(out, "assessment_id", id);
    return ok(out);
}

static const AppError ERR_BLUEPRINT_LOCKED = {CODE_INVALID_STATE,
                                              "Only waiting rooms can change their blueprint"};
static const char SQL_UPDATE_ROOM_BLUEPRINT[] =
    "UPDATE assessments SET question_count=?,topic_id=NULL,difficulty=NULL WHERE id=?";
static const AppError ERR_BLUEPRINT_UPDATE_FAILED = {CODE_INTERNAL_ERROR, "Unable to update room"};

static cJSON *update_blueprint(App *a, Client *c, cJSON *s, cJSON *d) {
    int64_t id = jint(s, "id");
    if (jint(s, "owner_id") != c->user_id)
        return fail(ERR_ACCESS_DENIED);
    if (!eq(jstr(s, "status"), "WAITING"))
        return fail(ERR_BLUEPRINT_LOCKED);
    cJSON *plan = NULL;
    cJSON *err = blueprint_prepare(a, cJSON_GetObjectItemCaseSensitive(d, "selection"), &plan);
    if (err)
        return err;
    if (!store_rule(a, id, plan) || db_run(a, SQL_UPDATE_ROOM_BLUEPRINT, "ii",
                                           I(jint(plan, "question_count")), I(id)) != SQLITE_OK) {
        cJSON_Delete(plan);
        return fail(ERR_BLUEPRINT_UPDATE_FAILED);
    }
    audit_log(a, c->user_id, "ROOM_UPDATE_BLUEPRINT", id, jstr(plan, "mode"));
    cJSON *out = object();
    num(out, "assessment_id", id);
    num(out, "question_count", jint(plan, "question_count"));
    cJSON_AddItemToObject(out, "selection", plan);
    return ok(out);
}

static const char SQL_ROOM_ROSTER[] =
    "SELECT m.user_id,u.username,m.joined_at FROM room_members m JOIN users u ON u.id=m.user_id WHERE "
    "m.assessment_id=? ORDER BY m.joined_at,m.user_id";
static const char SQL_PARTICIPANT_ATTEMPT[] =
    "SELECT id FROM attempts WHERE assessment_id=? AND user_id=?";

static cJSON *room_detail(App *a, Client *c, cJSON *s) {
    int64_t id = jint(s, "id");
    int owner = jint(s, "owner_id") == c->user_id, joined = member(a, id, c->user_id);
    if (teacher(c) && !owner)
        return fail(ERR_ACCESS_DENIED);
    if (!owner && !joined && (!eq(jstr(s, "privacy"), "PUBLIC") || !room_allowed(a, c, s)))
        return fail(ERR_ACCESS_DENIED);
    cJSON *out = object();
    cJSON *room = copy(s);
    if (!owner)
        cJSON_DeleteItemFromObject(room, "access_code");
    cJSON_AddItemToObject(out, "room", room);
    cJSON *plan = read_rules(a, id);
    if (plan && plan->child)
        cJSON_AddItemToObject(out, "selection", plan);
    else
        cJSON_Delete(plan);
    cJSON_AddStringToObject(out, "status", jstr(s, "status"));
    num(out, "assessment_id", id);
    if (owner || joined)
        cJSON_AddItemToObject(out, "members", db_all(a, SQL_ROOM_ROSTER, "i", I(id)));
    cJSON *t = db_one(a, SQL_PARTICIPANT_ATTEMPT, "ii", I(id), I(c->user_id));
    if (t)
        num(out, "own_attempt_id", jint(t, "id"));
    else
        cJSON_AddNullToObject(out, "own_attempt_id");
    cJSON_Delete(t);
    return ok(out);
}

static const char SQL_ROOM_RESULTS[] = "SELECT t.*,u.username FROM attempts t JOIN users u ON "
                                       "u.id=t.user_id WHERE t.assessment_id=? ORDER BY t.user_id";

static cJSON *room_results(App *a, Client *c, cJSON *s) {
    int64_t id = jint(s, "id");
    if (jint(s, "owner_id") != c->user_id)
        return fail(ERR_ACCESS_DENIED);
    cJSON *rows = db_all(a, SQL_ROOM_RESULTS, "i", I(id)), *r;
    if (!teacher(c) && !eq(jstr(s, "status"), "FINISHED"))
        cJSON_ArrayForEach(r, rows) hide_score(r);
    return list_response(rows);
}

static const char SQL_TEACHER_ROOMS[] =
    "SELECT s.id,s.id AS "
    "assessment_id,s.title,s.owner_id,s.class_id,s.question_count,s.duration_seconds,s.privacy,s."
    "capacity,s.status,s.started_at,s.deadline_at,(SELECT COUNT(*) FROM room_members m WHERE "
    "m.assessment_id=s.id) AS member_count FROM assessments s WHERE s.mode='ROOM' AND s.owner_id=? AND "
    "(s.class_id IS NULL OR EXISTS(SELECT 1 FROM classes cl WHERE cl.id=s.class_id AND "
    "cl.owner_id=s.owner_id)) ORDER BY s.id DESC";
static const char SQL_STUDENT_ROOMS[] =
    "SELECT s.id,s.id AS "
    "assessment_id,s.title,s.owner_id,s.class_id,s.question_count,s.duration_seconds,s.privacy,s."
    "capacity,s.status,s.started_at,s.deadline_at,(SELECT COUNT(*) FROM room_members m WHERE "
    "m.assessment_id=s.id) AS member_count FROM assessments s WHERE s.mode='ROOM' AND ((s.owner_id=? "
    "AND (s.class_id IS NULL OR (?=1 AND EXISTS(SELECT 1 FROM classes c WHERE c.id=s.class_id AND "
    "c.owner_id=s.owner_id)))) OR EXISTS(SELECT 1 FROM room_members m WHERE m.assessment_id=s.id AND "
    "m.user_id=?) OR (s.privacy='PUBLIC' AND s.status='WAITING' AND (s.class_id IS NULL OR "
    "EXISTS(SELECT 1 FROM class_members m WHERE m.class_id=s.class_id AND m.user_id=? AND "
    "m.status='ACTIVE')))) ORDER BY s.id DESC";
static const AppError ERR_ROOM_NOT_FOUND = {CODE_NOT_FOUND, "Room not found"};

cJSON *handle_room(App *a, Client *c, const char *type, cJSON *d) {
    if (eq(type, "ROOM_CREATE"))
        return room_create(a, c, d);
    if (eq(type, "ROOM_LIST")) {
        if (teacher(c))
            return list_response(db_all(a, SQL_TEACHER_ROOMS, "i", I(c->user_id)));
        return list_response(db_all(a, SQL_STUDENT_ROOMS, "iiii", I(c->user_id), I(teacher(c)),
                                    I(c->user_id), I(c->user_id)));
    }
    if (eq(type, "ROOM_UPDATE_BLUEPRINT") || eq(type, "ROOM_JOIN") || eq(type, "ROOM_START") ||
        eq(type, "ROOM_END") || eq(type, "ROOM_DETAIL") || eq(type, "ROOM_RESULTS")) {
        int64_t id;
        if (!valid_int(d, "assessment_id", 1, INT_MAX, &id))
            return fail(ERR_INVALID_INPUT);
        cJSON *s = assessment(a, id);
        if (!s || !eq(jstr(s, "mode"), "ROOM")) {
            cJSON_Delete(s);
            return fail(ERR_ROOM_NOT_FOUND);
        }
        if (jint(s, "class_id") && jint(s, "owner_id") == c->user_id &&
            (!teacher(c) || !row_exists(a, SQL_OWNS_CLASS, jint(s, "class_id"), c->user_id))) {
            cJSON_Delete(s);
            return fail(ERR_ACCESS_DENIED);
        }
        cJSON *out;
        if (eq(type, "ROOM_UPDATE_BLUEPRINT"))
            out = update_blueprint(a, c, s, d);
        else if (eq(type, "ROOM_JOIN"))
            out = room_join(a, c, d, s);
        else if (eq(type, "ROOM_START"))
            out = room_start(a, c, s);
        else if (eq(type, "ROOM_END"))
            out = room_end(a, c, s);
        else if (eq(type, "ROOM_RESULTS"))
            out = room_results(a, c, s);
        else
            out = room_detail(a, c, s);
        cJSON_Delete(s);
        return out;
    }
    return NULL;
}
