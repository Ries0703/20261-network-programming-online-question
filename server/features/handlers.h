#ifndef FEATURE_HANDLERS_H
#define FEATURE_HANDLERS_H
#include "assessment.h"

/* features/attempts/results.c */
void hide_score(cJSON *t);
extern const AppError ERR_ATTEMPT_NOT_FOUND;
cJSON *result(App *a, Client *c, int64_t id, int include_paper);
cJSON *history(App *a, Client *c);
cJSON *statistics(App *a, Client *c);

/* features/attempts/scoring.c */
void finalize(App *a, int64_t id, const char *reason, int64_t when);
extern const char SQL_ROOM_AUDIENCE[];
void room_finished(App *a, int64_t id);

/* features/questions/selection.c */
int filters(cJSON *d, int64_t *topic, const char **difficulty);
int store_rule(App *a, int64_t id, cJSON *rules);
cJSON *read_rules(App *a, int64_t id);
cJSON *stored_paper(App *a, cJSON *s, cJSON **paper);

/* features/attempts/start.c */
int64_t new_attempt(App *a, int64_t exam, int64_t user, int64_t ordinal, int64_t start, int64_t deadline,
                    cJSON *questions);
cJSON *started(int64_t id, int64_t exam, int64_t deadline);

/* features/practice/practice.c */
cJSON *practice_start(App *a, Client *c, cJSON *d);

/* features/homework/start.c */
cJSON *homework_start(App *a, Client *c, cJSON *d);

/* features/attempts/answers.c */
cJSON *attempt_write(App *a, Client *c, cJSON *d, const char *type);

#endif
