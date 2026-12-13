#include "handlers.h"

cJSON *handle_exam(App *a, Client *c, const char *type, cJSON *d) {
    if (eq(type, "PRACTICE_START"))
        return practice_start(a, c, d);
    if (eq(type, "HOMEWORK_START"))
        return homework_start(a, c, d);
    if (eq(type, "HISTORY"))
        return history(a, c);
    if (eq(type, "STATISTICS"))
        return statistics(a, c);
    if (eq(type, "ANSWER_SET") || eq(type, "ATTEMPT_SUBMIT") || eq(type, "PRACTICE_ABANDON"))
        return attempt_write(a, c, d, type);
    if (eq(type, "ATTEMPT_GET") || eq(type, "ATTEMPT_RESULT")) {
        int64_t id;
        if (!valid_int(d, "attempt_id", 1, INT_MAX, &id))
            return fail(ERR_INVALID_INPUT);
        return result(a, c, id, eq(type, "ATTEMPT_GET"));
    }
    return NULL;
}
