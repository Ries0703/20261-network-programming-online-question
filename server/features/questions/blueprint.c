#include "app.h"
#include <sodium.h>
#include <string.h>

enum { LIMIT = 100, LEVELS = 3 };
static const char *level[] = {"EASY", "MEDIUM", "HARD"};
static const char *cell[] = {"easy", "medium", "hard"};

typedef struct {
    int id, capacity[LEVELS], count[LEVELS], total;
} Topic;
typedef struct {
    Topic topics[LIMIT];
    int size, count, quota[LEVELS], allowed[LEVELS], random, fixed;
} Plan;

static const char SQL_APPROVED_POOL_COUNTS[] =
    "SELECT t.id topic_id,t.name,count(CASE WHEN q.difficulty='EASY' THEN 1 END) easy,count(CASE WHEN "
    "q.difficulty='MEDIUM' THEN 1 END) medium,count(CASE WHEN q.difficulty='HARD' THEN 1 END) "
    "hard,count(q.id) total FROM topics t LEFT JOIN questions q ON q.topic_id=t.id AND "
    "q.status='APPROVED' WHERE t.status='APPROVED' GROUP BY t.id ORDER BY t.name,t.id";

static cJSON *inventory(App *a) {
    return db_all(a, SQL_APPROVED_POOL_COUNTS, "");
}

static const AppError ERR_POOL_READ_FAILED = {CODE_INTERNAL_ERROR, "Cannot read question pool"};

cJSON *pool_stats(App *a) {
    cJSON *items = inventory(a);
    if (!items)
        return fail(ERR_POOL_READ_FAILED);
    cJSON *data = cJSON_CreateObject();
    cJSON_AddItemToObject(data, "items", items);
    return ok(data);
}

static Topic *find_topic(Plan *p, int id) {
    for (int i = 0; i < p->size; i++)
        if (p->topics[i].id == id)
            return &p->topics[i];
    return NULL;
}

static int quotas(Plan *p, cJSON *percent) {
    if (!cJSON_IsObject(percent) || cJSON_GetArraySize(percent) != LEVELS)
        return 0;
    int sum = 0, remaining = p->count, remainder[LEVELS];
    for (int j = 0; j < LEVELS; j++) {
        int64_t value;
        if (!valid_int(percent, level[j], 0, 100, &value))
            return 0;
        sum += value;
        p->quota[j] = value * p->count / 100;
        remainder[j] = value * p->count % 100;
        remaining -= p->quota[j];
    }
    if (sum != 100)
        return 0;
    // Chia phần nguyên trước, số câu còn lại dành cho các mức có phần dư lớn nhất.
    while (remaining-- > 0) {
        int best = 0;
        for (int j = 1; j < LEVELS; j++)
            if (remainder[j] > remainder[best])
                best = j;
        p->quota[best]++;
        remainder[best] = -1;
    }
    return 1;
}

static int parse_plan(Plan *p, cJSON *s) {
    if (!cJSON_IsObject(s))
        return 0;
    const char *mode = jstr(s, "mode");
    int custom = !strcmp(mode, "CUSTOM");
    p->random = !strcmp(mode, "RANDOM");
    if (!custom && !p->random && strcmp(mode, "BALANCED"))
        return 0;
    cJSON *matrix = cJSON_GetObjectItemCaseSensitive(s, "blueprint");
    cJSON *ids = cJSON_GetObjectItemCaseSensitive(s, "topic_ids");
    cJSON *count = cJSON_GetObjectItemCaseSensitive(s, "question_count");
    cJSON *rows = custom ? matrix : ids;
    p->fixed = matrix != NULL;
    if (cJSON_GetArraySize(s) != (custom ? 2 + (count != NULL) : 4 + p->fixed))
        return 0;
    if (!cJSON_IsArray(rows) || !rows->child || cJSON_GetArraySize(rows) > LIMIT)
        return 0;
    if ((!custom || count) && !valid_int(s, "question_count", 1, LIMIT, NULL))
        return 0;
    p->count = jint(s, "question_count");
    cJSON *row;
    cJSON_ArrayForEach(row, rows) {
        cJSON *id = custom ? cJSON_GetObjectItemCaseSensitive(row, "topic_id") : row;
        if (!cJSON_IsNumber(id) || id->valueint < 1 || id->valuedouble != id->valueint ||
            find_topic(p, id->valueint))
            return 0;
        p->topics[p->size++].id = id->valueint;
    }
    if (p->random) {
        cJSON *levels = cJSON_GetObjectItemCaseSensitive(s, "difficulties");
        if (matrix || !cJSON_IsArray(levels) || !levels->child)
            return 0;
        cJSON_ArrayForEach(row, levels) {
            if (!cJSON_IsString(row))
                return 0;
            int j = 0;
            while (j < LEVELS && strcmp(row->valuestring, level[j]))
                j++;
            if (j == LEVELS || p->allowed[j])
                return 0;
            p->allowed[j] = 1;
        }
        return 1;
    }
    if (!custom &&
        (p->size > p->count || !quotas(p, cJSON_GetObjectItemCaseSensitive(s, "difficulty_percent"))))
        return 0;
    if (!matrix)
        return 1;
    if (!cJSON_IsArray(matrix) || cJSON_GetArraySize(matrix) != p->size)
        return 0;
    int total = 0, columns[LEVELS] = {0};
    cJSON_ArrayForEach(row, matrix) {
        if (!cJSON_IsObject(row) || cJSON_GetArraySize(row) != 4 ||
            !valid_int(row, "topic_id", 1, INT32_MAX, NULL))
            return 0;
        Topic *t = find_topic(p, jint(row, "topic_id"));
        if (!t || t->total)
            return 0;
        for (int j = 0; j < LEVELS; j++) {
            if (!valid_int(row, cell[j], 0, LIMIT, NULL))
                return 0;
            t->count[j] = jint(row, cell[j]);
            columns[j] += t->count[j];
            t->total += t->count[j];
        }
        if (!t->total)
            return 0;
        total += t->total;
    }
    if (total > LIMIT || (count && total != p->count))
        return 0;
    p->count = total;
    for (int j = 0; j < LEVELS; j++)
        if (!custom && columns[j] != p->quota[j])
            return 0;
    return 1;
}

/* Unit min-cost flow. A topic's next question costs (n+1)^2 - n^2.
 * All other edges cost zero, so search the residual graph for the least
 * loaded reachable topic. Reverse edges let earlier assignments move. */
static void assign_one(Plan *p, int start) {
    int queue[LEVELS] = {start}, length = 1;
    Topic *via[LEVELS] = {NULL}, *best = NULL;
    int from[LIMIT] = {0};
    for (int k = 0; k < length; k++) {
        int j = queue[k];
        for (int i = 0; i < p->size; i++) {
            Topic *t = &p->topics[i];
            if (from[i] || t->count[j] >= t->capacity[j])
                continue;
            from[i] = j + 1;
            if (!best || t->total < best->total)
                best = t;
            for (int d = 0; d < LEVELS; d++) {
                if (d != start && !via[d] && t->count[d]) {
                    via[d] = t;
                    queue[length++] = d;
                }
            }
        }
    }
    /* Column capacity was checked before calling this function. */
    best->total++;
    while (best) {
        int j = from[best - p->topics] - 1;
        best->count[j]++;
        best = via[j];
        if (best)
            best->count[j]--;
    }
}

static void shortage(cJSON *details, int id, const char *difficulty, int requested, int available) {
    if (requested <= available)
        return;
    cJSON *item = cJSON_CreateObject();
    cJSON_AddNumberToObject(item, "topic_id", id);
    cJSON_AddStringToObject(item, "difficulty", difficulty);
    cJSON_AddNumberToObject(item, "requested", requested);
    cJSON_AddNumberToObject(item, "available", available);
    cJSON_AddNumberToObject(item, "missing", requested - available);
    cJSON_AddItemToArray(details, item);
}

static const AppError ERR_INVALID_SELECTION = {CODE_INVALID_SELECTION, "Invalid question selection"};
static const AppError ERR_UNAPPROVED_TOPIC = {CODE_INVALID_SELECTION, "Unknown or unapproved topic"};
static const AppError ERR_INSUFFICIENT_POOL = {CODE_INSUFFICIENT_QUESTIONS,
                                               "Cannot satisfy selection with approved questions"};

static cJSON *check_plan(App *a, Plan *p, cJSON *s) {
    if (!parse_plan(p, s))
        return fail(ERR_INVALID_SELECTION);
    cJSON *items = inventory(a), *row;
    if (!items)
        return fail(ERR_POOL_READ_FAILED);
    int found = 0, capacity[LEVELS] = {0}, available = 0;
    cJSON_ArrayForEach(row, items) {
        Topic *t = find_topic(p, jint(row, "topic_id"));
        if (!t)
            continue;
        found++;
        for (int j = 0; j < LEVELS; j++) {
            t->capacity[j] = jint(row, cell[j]);
            capacity[j] += t->capacity[j];
            if (p->allowed[j])
                available += t->capacity[j];
        }
    }
    cJSON_Delete(items);
    if (found != p->size)
        return fail(ERR_UNAPPROVED_TOPIC);
    cJSON *details = cJSON_CreateArray();
    if (p->random) {
        shortage(details, 0, "ANY", p->count, available);
    } else if (p->fixed) {
        for (int i = 0; i < p->size; i++) {
            Topic *t = &p->topics[i];
            for (int j = 0; j < LEVELS; j++)
                shortage(details, t->id, level[j], t->count[j], t->capacity[j]);
        }
    } else {
        for (int j = 0; j < LEVELS; j++)
            shortage(details, 0, level[j], p->quota[j], capacity[j]);
        if (!details->child) {
            for (int j = 0; j < LEVELS; j++)
                for (int n = 0; n < p->quota[j]; n++)
                    assign_one(p, j);
            for (int i = 0; i < p->size; i++)
                shortage(details, p->topics[i].id, "ANY", 1, p->topics[i].total);
        }
    }
    if (details->child) {
        return fail_with_details(ERR_INSUFFICIENT_POOL, details);
    }
    cJSON_Delete(details);
    return NULL;
}

cJSON *blueprint_prepare(App *a, cJSON *selection, cJSON **normalized) {
    Plan p = {0};
    *normalized = NULL;
    cJSON *error = check_plan(a, &p, selection);
    if (error)
        return error;
    cJSON *out = cJSON_Duplicate(selection, 1);
    if (!cJSON_GetObjectItemCaseSensitive(out, "question_count"))
        cJSON_AddNumberToObject(out, "question_count", p.count);
    if (!p.random && !p.fixed) {
        cJSON *matrix = cJSON_AddArrayToObject(out, "blueprint");
        for (int i = 0; i < p.size; i++) {
            Topic *t = &p.topics[i];
            cJSON *row = cJSON_CreateObject();
            cJSON_AddNumberToObject(row, "topic_id", t->id);
            for (int j = 0; j < LEVELS; j++)
                cJSON_AddNumberToObject(row, cell[j], t->count[j]);
            cJSON_AddItemToArray(matrix, row);
        }
    }
    *normalized = out;
    return NULL;
}

/* Each fixed cell has its own reservoir. RANDOM uses one reservoir across
 * all eligible cells. Only the selected question bodies enter memory. */
typedef struct {
    int offset, size;
    uint32_t seen;
} Reservoir;

static const AppError ERR_MISSING_BLUEPRINT = {CODE_INVALID_SELECTION, "Missing confirmed blueprint"};
static const char SQL_ELIGIBLE_QUESTION_IDS[] =
    "SELECT q.id,q.topic_id,q.difficulty FROM questions q JOIN topics t ON t.id=q.topic_id WHERE "
    "q.status='APPROVED' AND t.status='APPROVED'";
static const AppError ERR_ELIGIBLE_QUESTIONS_READ_FAILED = {CODE_INTERNAL_ERROR,
                                                            "Cannot read eligible questions"};
static const AppError ERR_SAMPLING_FAILED = {CODE_INTERNAL_ERROR, "Cannot sample eligible questions"};
static const AppError ERR_POOL_CHANGED = {CODE_INSUFFICIENT_QUESTIONS, "Pool changed during draw"};
static const char SQL_SELECTED_QUESTION[] =
    "SELECT q.* FROM questions q JOIN topics t ON t.id=q.topic_id WHERE q.id=? AND q.status='APPROVED' "
    "AND t.status='APPROVED'";
static const AppError ERR_QUESTION_LOAD_FAILED = {CODE_INTERNAL_ERROR, "Cannot load selected question"};

cJSON *blueprint_draw(App *a, cJSON *normalized, cJSON **questions) {
    Plan p = {0};
    *questions = NULL;
    cJSON *error = check_plan(a, &p, normalized);
    if (error)
        return error;
    if (!p.random && !p.fixed)
        return fail(ERR_MISSING_BLUEPRINT);
    Reservoir pools[LIMIT][LEVELS] = {0}, all = {0, p.count, 0};
    int offset = 0;
    for (int i = 0; i < p.size; i++) {
        for (int j = 0; j < LEVELS; j++) {
            pools[i][j].offset = offset;
            pools[i][j].size = p.topics[i].count[j];
            offset += pools[i][j].size;
        }
    }
    sqlite3_int64 ids[LIMIT] = {0};
    sqlite3_stmt *st = NULL;
    const char *sql = SQL_ELIGIBLE_QUESTION_IDS;
    if (sqlite3_prepare_v2(a->db, sql, -1, &st, NULL) != SQLITE_OK) {
        a->db_failed = 1;
        return fail(ERR_ELIGIBLE_QUESTIONS_READ_FAILED);
    }
    int rc, selected = 0;
    while ((rc = sqlite3_step(st)) == SQLITE_ROW) {
        Topic *t = find_topic(&p, sqlite3_column_int(st, 1));
        if (!t)
            continue;
        const char *difficulty = (const char *)sqlite3_column_text(st, 2);
        int j = 0;
        while (j < LEVELS && strcmp(difficulty, level[j]))
            j++;
        if (j == LEVELS || (p.random && !p.allowed[j]))
            continue;
        Reservoir *r = p.random ? &all : &pools[t - p.topics][j];
        if (!r->size)
            continue;
        r->seen++;
        int slot;
        if (r->seen <= (uint32_t)r->size) {
            slot = r->seen - 1;
            selected++;
        } else {
            uint32_t candidate = randombytes_uniform(r->seen);
            if (candidate >= (uint32_t)r->size)
                continue;
            slot = candidate;
        }
        ids[r->offset + slot] = sqlite3_column_int64(st, 0);
    }
    sqlite3_finalize(st);
    if (rc != SQLITE_DONE) {
        a->db_failed = 1;
        return fail(ERR_SAMPLING_FAILED);
    }
    if (selected != p.count)
        return fail(ERR_POOL_CHANGED);
    // Trộn cả đề sau khi gộp các ô, tránh để tất cả câu dễ đứng đầu.
    for (int i = p.count - 1; i > 0; i--) {
        int j = randombytes_uniform(i + 1);
        sqlite3_int64 tmp = ids[i];
        ids[i] = ids[j];
        ids[j] = tmp;
    }
    cJSON *paper = cJSON_CreateArray();
    for (int i = 0; i < p.count; i++) {
        cJSON *q = db_one(a, SQL_SELECTED_QUESTION, "i", ids[i]);
        if (!q) {
            cJSON_Delete(paper);
            return fail(ERR_QUESTION_LOAD_FAILED);
        }
        cJSON_AddItemToArray(paper, q);
    }
    *questions = paper;
    return NULL;
}
