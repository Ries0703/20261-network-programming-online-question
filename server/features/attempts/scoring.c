#include "handlers.h"

static const char SQL_FINALIZE_ACTIVE_ATTEMPT[] =
    "UPDATE attempts SET status='FINALIZED',finalized_at=?,end_reason=?,correct_count=(SELECT COUNT(*) "
    "FROM attempt_items q JOIN answers r ON r.attempt_id=q.attempt_id AND r.question_id=q.question_id "
    "WHERE q.attempt_id=attempts.id AND r.choice=q.correct_choice),valid_count=(SELECT COUNT(*) FROM "
    "attempt_items q WHERE q.attempt_id=attempts.id) WHERE id=? AND status='ACTIVE'";
static const char SQL_CALCULATE_SCORE[] =
    "UPDATE attempts SET score=CASE WHEN valid_count>0 THEN 100.0*correct_count/valid_count ELSE 0 END "
    "WHERE id=? AND status='FINALIZED' AND score IS NULL";
static const char SQL_CLOSE_PRACTICE[] =
    "UPDATE assessments SET status='FINISHED' WHERE mode='PRACTICE' AND id=(SELECT assessment_id FROM "
    "attempts WHERE id=? AND status='FINALIZED')";
static const char SQL_AUDIT_AUTO_FINALIZATION[] =
    "INSERT INTO audit(actor_id,action,resource_id,detail,created_at) "
    "VALUES(NULL,'ATTEMPT_FINALIZED',?,?,?)";

void finalize(App *a, int64_t id, const char *reason, int64_t when) {
    // Submit và timer cùng đi qua đây. Chỉ lần chuyển từ ACTIVE mới ghi điểm và gửi thông báo.
    int rc = db_run(a, SQL_FINALIZE_ACTIVE_ATTEMPT, "isi", I(when), reason, I(id));
    if (rc != SQLITE_OK || !sqlite3_changes(a->db))
        return;
    db_run(a, SQL_CALCULATE_SCORE, "i", I(id));
    db_run(a, SQL_CLOSE_PRACTICE, "i", I(id));
    cJSON *t = attempt(a, id), *event = object();
    if (eq(reason, "MANUAL"))
        audit_log(a, jint(t, "user_id"), "ATTEMPT_FINALIZED", id, reason);
    else
        db_run(a, SQL_AUDIT_AUTO_FINALIZATION, "isi", I(id), reason, I(time(NULL)));
    num(event, "attempt_id", id);
    num(event, "assessment_id", jint(t, "assessment_id"));
    cJSON_AddStringToObject(event, "end_reason", reason);
    notify_user(a, jint(t, "user_id"), "ATTEMPT_FINALIZED", event);
    if (eq(jstr(t, "mode"), "HOMEWORK") && jint(t, "owner_id") != jint(t, "user_id")) {
        event = object();
        num(event, "attempt_id", id);
        num(event, "assessment_id", jint(t, "assessment_id"));
        num(event, "user_id", jint(t, "user_id"));
        notify_user(a, jint(t, "owner_id"), "HOMEWORK_SUBMITTED", event);
    }
    cJSON_Delete(t);
}

const char SQL_ROOM_AUDIENCE[] = "SELECT user_id FROM room_members WHERE assessment_id=? UNION "
                                 "SELECT owner_id AS user_id FROM assessments WHERE id=?";

void room_finished(App *a, int64_t id) {
    cJSON *users = db_all(a, SQL_ROOM_AUDIENCE, "ii", I(id), I(id)), *u;
    cJSON_ArrayForEach(u, users) {
        cJSON *event = object();
        num(event, "assessment_id", id);
        notify_user(a, jint(u, "user_id"), "ROOM_FINISHED", event);
    }
    cJSON_Delete(users);
}

static const char SQL_EXPIRED_ATTEMPTS[] = "SELECT id,deadline_at FROM attempts WHERE status='ACTIVE' "
                                           "AND deadline_at IS NOT NULL AND deadline_at<=?";
static const char SQL_EXPIRED_ROOMS[] =
    "SELECT id FROM assessments WHERE mode='ROOM' AND status='ONGOING' AND deadline_at<=?";
static const char SQL_FINISH_EXPIRED_ROOM[] =
    "UPDATE assessments SET status='FINISHED' WHERE id=? AND status='ONGOING'";
static const char SQL_CLOSE_DUE_HOMEWORK[] = "UPDATE assessments SET status='FINISHED' WHERE "
                                             "mode='HOMEWORK' AND status='PUBLISHED' AND due_at<=?";

void exam_tick(App *a) {
    int64_t now = (int64_t)time(NULL);
    cJSON *rows = db_all(a, SQL_EXPIRED_ATTEMPTS, "i", I(now));
    cJSON *r;
    cJSON_ArrayForEach(r, rows) finalize(a, jint(r, "id"), "TIMEOUT", jint(r, "deadline_at"));
    cJSON_Delete(rows);
    rows = db_all(a, SQL_EXPIRED_ROOMS, "i", I(now));
    cJSON_ArrayForEach(r, rows) {
        int64_t id = jint(r, "id");
        db_run(a, SQL_FINISH_EXPIRED_ROOM, "i", I(id));
        room_finished(a, id);
    }
    cJSON_Delete(rows);
    db_run(a, SQL_CLOSE_DUE_HOMEWORK, "i", I(now));
}
