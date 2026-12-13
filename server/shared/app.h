#ifndef APP_H
#define APP_H
#include "errors.h"
#include <cjson/cJSON.h>
#include <pthread.h>
#include <sqlite3.h>
#include <stdatomic.h>
#include <stdint.h>
#include <time.h>
#define MAX_FRAME (1024 * 1024)
typedef struct Client Client;
typedef struct App {
    sqlite3 *db;
    // Giữ dấu lỗi cho tới khi process() quyết định commit hay rollback toàn bộ request.
    int db_failed;
    pthread_mutex_t mutex;
    pthread_mutex_t clients_mutex;
    Client *clients;
    atomic_int running;
} App;
struct Client {
    App *app;
    int fd;
    atomic_int user_id;
    char role[16];
    char username[40];
    char token_hash[65];
    int64_t expires_at;
    int64_t received_at;
    pthread_mutex_t write_mutex;
    Client *next;
};
const char *jstr(const cJSON *o, const char *key);
int64_t jint(const cJSON *o, const char *key);
int jbool(const cJSON *o, const char *key);
int valid_int(const cJSON *o, const char *key, int64_t min, int64_t max, int64_t *out);
int text_ok(const char *s, size_t min, size_t max);
cJSON *ok(cJSON *data);
extern const char SQL_REVOKE_USER_SESSIONS[];
extern const char SQL_APPROVED_TOPIC[];
extern const char SQL_ACTIVE_STUDENT[];
cJSON *db_one(App *a, const char *sql, const char *types, ...);
cJSON *db_all(App *a, const char *sql, const char *types, ...);
int db_run(App *a, const char *sql, const char *types, ...);
int db_init(App *a, const char *filename);
void notify_user(App *a, int64_t user_id, const char *event, cJSON *data);
void audit_log(App *a, int64_t actor_id, const char *action, int64_t resource_id, const char *detail);
cJSON *handle_auth(App *a, Client *c, const char *type, cJSON *data);
cJSON *authorize_use_case(Client *c, const char *type);
const char *trace_command(const char *command);
cJSON *handle_admin(App *a, Client *c, const char *type, cJSON *data);
cJSON *handle_questions(App *a, Client *c, const char *type, cJSON *data);
cJSON *handle_classes(App *a, Client *c, const char *type, cJSON *data);
cJSON *handle_homework(App *a, Client *c, const char *type, cJSON *data);
cJSON *handle_room(App *, Client *, const char *, cJSON *);
cJSON *handle_exam(App *a, Client *c, const char *type, cJSON *data);
int selection_valid(App *, cJSON *, int64_t);
int selection_save(App *, int64_t, cJSON *);
cJSON *select_paper(App *, cJSON *, int64_t, int64_t, const char *);
cJSON *pool_stats(App *);
cJSON *blueprint_prepare(App *, cJSON *, cJSON **);
cJSON *blueprint_draw(App *, cJSON *, cJSON **);
cJSON *prepare_selection(App *, const char *, cJSON *);
void exam_tick(App *a);
#endif
