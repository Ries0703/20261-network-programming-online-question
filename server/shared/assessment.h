#ifndef ASSESSMENT_H
#define ASSESSMENT_H
#include "app.h"
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>

#define I(v) ((sqlite3_int64)(v))

/* shared/assessment.c */
int eq(const char *a, const char *b);
int64_t clock_now(Client *c);
cJSON *object(void);
cJSON *copy(const cJSON *v);
void num(cJSON *o, const char *k, int64_t v);
extern const AppError ERR_INVALID_INPUT;
extern const AppError ERR_ACCESS_DENIED;
int teacher(Client *c);
cJSON *assessment(App *a, int64_t id);
cJSON *attempt(App *a, int64_t id);
int row_exists(App *a, const char *sql, int64_t x, int64_t y);
int member(App *a, int64_t room, int64_t user);
int recipient(App *a, int64_t exam, int64_t user, int required);
int class_member(App *a, int64_t cls, int64_t user);
int owns_attempt(Client *c, const cJSON *t);
extern const char SQL_OWNS_CLASS[];
int reads_attempt(App *a, Client *c, const cJSON *t);

extern const AppError ERR_INSUFFICIENT_QUESTIONS;
extern const AppError ERR_ATTEMPT_CREATE_FAILED;

/* shared/validation.c */
int is_role(Client *c, const char *role);
int editor(Client *c);
int has_field(cJSON *d, const char *key);
int string_field(cJSON *d, const char *key);
int meaningful_text(const char *value, size_t max);
int one_of(const char *value, const char *a, const char *b, const char *c);
extern const AppError ERR_INVALID_ARGUMENT;
extern const AppError ERR_MANAGEMENT_DENIED;
cJSON *list_response(cJSON *rows);
cJSON *identifier(int64_t id);
int approved_topic(App *a, int64_t id);
int owns_class(App *a, Client *c, int64_t id);

#endif
