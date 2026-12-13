#include "handlers.h"

int filters(cJSON *d, int64_t *topic, const char **difficulty) {
    cJSON *v = cJSON_GetObjectItemCaseSensitive(d, "topic_id");
    *topic = 0;
    *difficulty = jstr(d, "difficulty");
    if (v && !cJSON_IsNull(v) && !valid_int(d, "topic_id", 1, INT_MAX, topic))
        return 0;
    if (cJSON_GetObjectItemCaseSensitive(d, "difficulty") &&
        !cJSON_IsNull(cJSON_GetObjectItemCaseSensitive(d, "difficulty")) && !eq(*difficulty, "EASY") &&
        !eq(*difficulty, "MEDIUM") && !eq(*difficulty, "HARD"))
        return 0;
    return 1;
}

static const char *levels[] = {"EASY", "MEDIUM", "HARD"};
int selection_valid(App *a, cJSON *d, int64_t count) {
    cJSON *ids = cJSON_GetObjectItemCaseSensitive(d, "topic_ids");
    cJSON *mix = cJSON_GetObjectItemCaseSensitive(d, "difficulty_counts");
    if (ids) {
        if (cJSON_HasObjectItem(d, "topic_id") || !cJSON_IsArray(ids) || !cJSON_GetArraySize(ids) ||
            cJSON_GetArraySize(ids) > 100)
            return 0;
        cJSON *v;
        cJSON_ArrayForEach(v, ids) {
            if (!cJSON_IsNumber(v) || v->valuedouble < 1 || v->valuedouble > INT_MAX ||
                v->valuedouble != v->valueint)
                return 0;
            cJSON *topic = db_one(a, SQL_APPROVED_TOPIC, "i", I(v->valueint));
            if (!topic)
                return 0;
            cJSON_Delete(topic);
        }
    }
    if (mix) {
        if (cJSON_HasObjectItem(d, "difficulty") || !cJSON_IsObject(mix) || cJSON_GetArraySize(mix) != 3)
            return 0;
        int64_t total = 0, n;
        for (int i = 0; i < 3; i++) {
            if (!valid_int(mix, levels[i], 0, count, &n))
                return 0;
            total += n;
        }
        if (total != count)
            return 0;
    }
    return 1;
}
// Only the server computes the effective count and approves a stored plan.
cJSON *prepare_selection(App *a, const char *type, cJSON *d) {
    if (eq(type, "QUESTION_POOL_STATS"))
        return pool_stats(a);
    cJSON *normalized = NULL;
    if (eq(type, "BLUEPRINT_PREVIEW")) {
        cJSON *err = blueprint_prepare(a, d, &normalized);
        return err ? err : ok(normalized);
    }
    if (!eq(type, "ROOM_CREATE") && !eq(type, "PRACTICE_START") && !eq(type, "HOMEWORK_CREATE"))
        return NULL;
    cJSON *sel = cJSON_GetObjectItemCaseSensitive(d, "selection");
    if (!sel)
        return NULL; // Legacy clients use the flat fields.
    if (cJSON_HasObjectItem(d, "topic_id") || cJSON_HasObjectItem(d, "topic_ids") ||
        cJSON_HasObjectItem(d, "difficulty") || cJSON_HasObjectItem(d, "difficulty_counts"))
        return fail(ERR_INVALID_INPUT);
    cJSON *err = blueprint_prepare(a, sel, &normalized);
    if (err)
        return err;
    int64_t count = jint(normalized, "question_count"), provided;
    if (cJSON_HasObjectItem(d, "question_count") &&
        (!valid_int(d, "question_count", 1, 100, &provided) || provided != count)) {
        cJSON_Delete(normalized);
        return fail(ERR_INVALID_INPUT);
    }
    if (!cJSON_HasObjectItem(d, "question_count"))
        num(d, "question_count", count);
    cJSON_ReplaceItemInObjectCaseSensitive(d, "selection", normalized);
    return NULL;
}

static const char SQL_UPSERT_SELECTION_RULES[] =
    "INSERT INTO selection_rules(assessment_id,rule_json) VALUES(?,?) ON CONFLICT(assessment_id) DO "
    "UPDATE SET rule_json=excluded.rule_json";

int store_rule(App *a, int64_t id, cJSON *rules) {
    char *json = cJSON_PrintUnformatted(rules);
    if (!json)
        return 0;
    int rc = db_run(a, SQL_UPSERT_SELECTION_RULES, "is", I(id), json);
    free(json);
    return rc == SQLITE_OK;
}
int selection_save(App *a, int64_t id, cJSON *d) {
    cJSON *sel = cJSON_GetObjectItemCaseSensitive(d, "selection");
    if (sel)
        return store_rule(a, id, sel);
    cJSON *rules = object();
    const char *keys[] = {"topic_ids", "difficulty_counts"};
    for (int i = 0; i < 2; i++) {
        cJSON *v = cJSON_GetObjectItemCaseSensitive(d, keys[i]);
        if (v)
            cJSON_AddItemToObject(rules, keys[i], copy(v));
    }
    if (!rules->child) {
        cJSON_Delete(rules);
        return 1;
    }
    int saved = store_rule(a, id, rules);
    cJSON_Delete(rules);
    return saved;
}

static const char SQL_DRAW_LEGACY_QUESTIONS[] =
    "SELECT q.* FROM questions q JOIN topics p ON p.id=q.topic_id WHERE q.status='APPROVED' AND "
    "p.status='APPROVED' AND (?=0 OR q.topic_id=?) AND (?='' OR q.difficulty=?) AND (?=0 OR q.topic_id "
    "IN (SELECT value FROM json_each(?))) ORDER BY RANDOM() LIMIT ?";

cJSON *select_paper(App *a, cJSON *d, int64_t count, int64_t topic, const char *difficulty) {
    cJSON *ids = cJSON_GetObjectItemCaseSensitive(d, "topic_ids");
    cJSON *mix = cJSON_GetObjectItemCaseSensitive(d, "difficulty_counts");
    char *json = ids ? cJSON_PrintUnformatted(ids) : NULL;
    cJSON *paper = cJSON_CreateArray();
    if (ids && !json)
        return paper;
    for (int i = 0; i < (mix ? 3 : 1); i++) {
        const char *level = mix ? levels[i] : (difficulty ? difficulty : "");
        int64_t need = mix ? jint(mix, level) : count;
        if (!need)
            continue;
        cJSON *rows = db_all(a, SQL_DRAW_LEGACY_QUESTIONS, "iissisi", I(topic), I(topic), level, level,
                             I(ids != NULL), json ? json : "[]", I(need));
        while (rows && rows->child)
            cJSON_AddItemToArray(paper, cJSON_DetachItemFromArray(rows, 0));
        cJSON_Delete(rows);
    }
    free(json);
    return paper;
}

static const char SQL_SELECTION_RULES[] = "SELECT rule_json FROM selection_rules WHERE assessment_id=?";

cJSON *read_rules(App *a, int64_t id) {
    cJSON *row = db_one(a, SQL_SELECTION_RULES, "i", I(id));
    cJSON *rules = row ? cJSON_Parse(jstr(row, "rule_json")) : object();
    cJSON_Delete(row);
    return rules;
}

static const AppError ERR_RULES_READ_FAILED = {CODE_INTERNAL_ERROR, "Cannot read selection rules"};

// Room và homework lưu cách rút đề. Chỉ rút khi bắt đầu, không gọi lại khi resume.
cJSON *stored_paper(App *a, cJSON *s, cJSON **paper) {
    cJSON *rules = read_rules(a, jint(s, "id"));
    if (!rules)
        return fail(ERR_RULES_READ_FAILED);
    cJSON *err = NULL;
    if (cJSON_HasObjectItem(rules, "mode"))
        err = blueprint_draw(a, rules, paper);
    else
        *paper = select_paper(a, rules, jint(s, "question_count"), jint(s, "topic_id"),
                              jstr(s, "difficulty"));
    cJSON_Delete(rules);
    return err;
}
