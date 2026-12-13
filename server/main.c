#define _POSIX_C_SOURCE 200809L
#include "app.h"
#include <arpa/inet.h>
#include <errno.h>
#include <math.h>
#include <netinet/in.h>
#include <poll.h>
#include <signal.h>
#include <sodium.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <unistd.h>

static volatile sig_atomic_t stopping = 0;
static void stop_server(int sig) {
    (void)sig;
    stopping = 1;
}

static void pause_ms(long ms) {
    struct timespec t = {ms / 1000, (ms % 1000) * 1000000};
    nanosleep(&t, NULL);
}

static int send_json(Client *c, cJSON *o) {
    char *json = cJSON_PrintUnformatted(o);
    if (!json)
        return 0;
    size_t len = strlen(json);
    if (len > MAX_FRAME) {
        free(json);
        return 0;
    }
    json[len] = '\n';
    /* Không để event chen vào giữa một response. */
    pthread_mutex_lock(&c->write_mutex);
    size_t sent = 0;
    while (sent < len + 1) {
        ssize_t n = send(c->fd, json + sent, len + 1 - sent, MSG_NOSIGNAL);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            break;
        sent += (size_t)n;
    }
    pthread_mutex_unlock(&c->write_mutex);
    free(json);
    return sent == len + 1;
}

static const char SQL_VALIDATE_SESSION[] =
    "SELECT u.id,u.username,u.role,s.expires_at FROM sessions s JOIN users u ON u.id=s.user_id WHERE "
    "s.token_hash=? AND s.user_id=? AND s.ended_at IS NULL AND s.expires_at>? AND u.active=1";

static int session_valid(App *a, Client *c, int64_t now) {
    if (!c->user_id || !c->token_hash[0])
        return 0;
    cJSON *u = db_one(a, SQL_VALIDATE_SESSION, "sii", c->token_hash, (sqlite3_int64)c->user_id,
                      (sqlite3_int64)now);
    if (!u)
        return 0;
    snprintf(c->role, sizeof c->role, "%s", jstr(u, "role"));
    c->expires_at = jint(u, "expires_at");
    cJSON_Delete(u);
    return 1;
}

static int public_command(const char *s) {
    return !strcmp(s, "PING") || !strcmp(s, "HEALTH") || !strcmp(s, "REGISTER") || !strcmp(s, "LOGIN") ||
           !strcmp(s, "AUTH_RESUME");
}

static int shape_valid(cJSON *value, int depth) {
    if (depth > 24)
        return 0;
    if (cJSON_IsObject(value) || cJSON_IsArray(value)) {
        int count = 0;
        for (cJSON *p = value->child; p; p = p->next) {
            if (++count > 256 || !shape_valid(p, depth + 1))
                return 0;
            if (cJSON_IsObject(value))
                for (cJSON *q = value->child; q != p; q = q->next)
                    if (p->string && q->string && !strcmp(p->string, q->string))
                        return 0;
        }
    }
    return 1;
}

static int64_t monotonic_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* Caller holds app mutex. Trace only after commit/rollback, including rejected requests. */

static const char SQL_RECORD_TRACE[] =
    "INSERT INTO request_traces(user_id,command,request_id,result,duration_ms,created_at) "
    "VALUES(?,?,?,?,?,?)";
static const char MSG_TRACE_LOG[] = "[%lld] trace=%lld user=%d command=%s result=%s duration_ms=%lld\n";

static void record_trace(App *a, int user, const char *command, int64_t request_id, cJSON *reply,
                         int64_t started) {
    if (!strcmp(command, "PING") || !strcmp(command, "HEALTH") || !strcmp(command, "TRACES_LIST"))
        return;
    const char *code =
        jbool(reply, "ok") ? "OK" : jstr(cJSON_GetObjectItemCaseSensitive(reply, "error"), "code");
    sqlite3_int64 now = time(NULL), duration = monotonic_ms() - started;
    if (db_run(a, SQL_RECORD_TRACE, "isisii", (sqlite3_int64)user, command, (sqlite3_int64)request_id,
               code, duration, now) != SQLITE_OK)
        return;
    sqlite3_int64 id = sqlite3_last_insert_rowid(a->db);
    cJSON_AddNumberToObject(reply, "trace_id", (double)id);
    fprintf(stderr, MSG_TRACE_LOG, now, id, user, command, code, duration);
}

static const AppError ERR_INVALID_ENVELOPE = {
    CODE_BAD_REQUEST, "Expected type, positive integer request_id and object data"};
static const AppError ERR_INVALID_COMMAND_NAME = {CODE_BAD_REQUEST, "Invalid command name"};
static const char SQL_BEGIN[] = "BEGIN IMMEDIATE";
static const AppError ERR_DB_UNAVAILABLE = {CODE_INTERNAL, "Database unavailable"};
static const char SQL_COMMIT[] = "COMMIT";
static const char SQL_ROLLBACK[] = "ROLLBACK";
static const AppError ERR_DEADLINE_UPDATE_FAILED = {CODE_INTERNAL, "Deadline update failed"};
static const AppError ERR_UNKNOWN_COMMAND = {CODE_UNKNOWN_COMMAND, "Command is not implemented"};
static const AppError ERR_DB_OPERATION_FAILED = {CODE_INTERNAL,
                                                 "Database operation failed; no changes committed"};
static const AppError ERR_COMMIT_FAILED = {CODE_INTERNAL, "Could not commit operation"};

static cJSON *process(Client *c, const char *frame, size_t len) {
    int64_t started = monotonic_ms();
    const char *end = NULL;
    cJSON *req = cJSON_ParseWithLengthOpts(frame, len + 1, &end, 1);
    int64_t request_id = 0;
    cJSON *data = cJSON_GetObjectItemCaseSensitive(req, "data");
    const char *kind = jstr(req, "type");
    cJSON *result = NULL;
    if (!cJSON_IsObject(req) || !shape_valid(req, 0) || !cJSON_IsObject(data) || !text_ok(kind, 1, 64) ||
        !valid_int(req, "request_id", 1, 9007199254740991LL, &request_id))
        result = fail(ERR_INVALID_ENVELOPE);
    if (!result)
        for (size_t i = 0; kind[i]; i++)
            if (!((kind[i] >= 'A' && kind[i] <= 'Z') || kind[i] == '_')) {
                result = fail(ERR_INVALID_COMMAND_NAME);
                break;
            }
    App *a = c->app;
    pthread_mutex_lock(&a->mutex);
    int previous_user = c->user_id;
    const char *command = result ? "MALFORMED" : trace_command(kind);
    if (!result) {
        /* Chốt bài hết giờ ở giao dịch riêng. Nếu lệnh đến muộn bị rollback, điểm vẫn phải còn. */
        c->received_at = time(NULL);
        a->db_failed = 0;
        if (db_run(a, SQL_BEGIN, "") != SQLITE_OK)
            result = fail(ERR_DB_UNAVAILABLE);
        else {
            exam_tick(a);
            if (a->db_failed || db_run(a, SQL_COMMIT, "") != SQLITE_OK) {
                db_run(a, SQL_ROLLBACK, "");
                result = fail(ERR_DEADLINE_UPDATE_FAILED);
            }
        }
        if (!result) {
            c->received_at = time(NULL);
            a->db_failed = 0;
            if (db_run(a, SQL_BEGIN, "") != SQLITE_OK)
                result = fail(ERR_DB_UNAVAILABLE);
            else {
                if (!public_command(kind) && !session_valid(a, c, c->received_at)) {
                    c->user_id = 0;
                    c->token_hash[0] = 0;
                    result = fail(ERR_SESSION_EXPIRED);
                }
                if (!result)
                    result = authorize_use_case(c, kind);
                if (!result)
                    result = prepare_selection(a, kind, data);
                // NULL nghĩa là handler không nhận lệnh này. Có phản hồi, kể cả lỗi, thì dừng ở đó.
                if (!result)
                    result = handle_auth(a, c, kind, data);
                if (!result)
                    result = handle_admin(a, c, kind, data);
                if (!result)
                    result = handle_questions(a, c, kind, data);
                if (!result)
                    result = handle_classes(a, c, kind, data);
                if (!result)
                    result = handle_homework(a, c, kind, data);
                if (!result)
                    result = handle_exam(a, c, kind, data);
                if (!result)
                    result = handle_room(a, c, kind, data);
                if (!result)
                    result = fail(ERR_UNKNOWN_COMMAND);
                if (a->db_failed) {
                    cJSON_Delete(result);
                    result = fail(ERR_DB_OPERATION_FAILED);
                }
                if (jbool(result, "ok")) {
                    if (db_run(a, SQL_COMMIT, "") != SQLITE_OK) {
                        db_run(a, SQL_ROLLBACK, "");
                        cJSON_Delete(result);
                        result = fail(ERR_COMMIT_FAILED);
                        c->user_id = 0;
                        c->token_hash[0] = 0;
                    }
                } else
                    db_run(a, SQL_ROLLBACK, "");
            }
        }
    }
    record_trace(a, c->user_id ? c->user_id : previous_user, command, request_id, result, started);
    pthread_mutex_unlock(&a->mutex);
    cJSON_AddStringToObject(result, "type", "RESPONSE");
    cJSON_AddNumberToObject(result, "request_id", (double)request_id);
    cJSON_Delete(req);
    return result;
}

static const AppError ERR_FRAME_TOO_LARGE = {CODE_FRAME_TOO_LARGE, "Frame exceeds 1 MiB"};

static void *serve(void *arg) {
    Client *c = arg;
    App *a = c->app;
    char *frame = malloc(MAX_FRAME + 1);
    size_t used = 0;
    char buf[8192];
    int alive = frame != NULL;
    while (alive && !stopping) {
        ssize_t n = recv(c->fd, buf, sizeof buf, 0);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            break;
        // Một lần recv có thể chứa nhiều dòng hoặc chỉ nửa dòng. Giữ used qua lần đọc sau.
        for (ssize_t i = 0; i < n && alive; i++) {
            if (buf[i] == '\n') {
                if (used && frame[used - 1] == '\r')
                    used--;
                frame[used] = 0;
                cJSON *reply = process(c, frame, used);
                alive = send_json(c, reply);
                cJSON_Delete(reply);
                used = 0;
            } else if (used >= MAX_FRAME) {
                int64_t started = monotonic_ms();
                cJSON *reply = fail(ERR_FRAME_TOO_LARGE);
                pthread_mutex_lock(&a->mutex);
                record_trace(a, c->user_id, "MALFORMED", 0, reply, started);
                pthread_mutex_unlock(&a->mutex);
                cJSON_AddStringToObject(reply, "type", "RESPONSE");
                cJSON_AddNumberToObject(reply, "request_id", 0);
                send_json(c, reply);
                cJSON_Delete(reply);
                alive = 0;
            } else
                frame[used++] = buf[i];
        }
    }
    free(frame);
    pthread_mutex_lock(&a->clients_mutex);
    Client **slot = &a->clients;
    while (*slot && *slot != c)
        slot = &(*slot)->next;
    if (*slot)
        *slot = c->next;
    close(c->fd);
    pthread_mutex_unlock(&a->clients_mutex);
    pthread_mutex_destroy(&c->write_mutex);
    free(c);
    return NULL;
}

static void *timer_loop(void *arg) {
    App *a = arg;
    while (!stopping) {
        pthread_mutex_lock(&a->mutex);
        a->db_failed = 0;
        if (db_run(a, SQL_BEGIN, "") == SQLITE_OK) {
            exam_tick(a);
            if (a->db_failed || db_run(a, SQL_COMMIT, "") != SQLITE_OK)
                db_run(a, SQL_ROLLBACK, "");
        }
        pthread_mutex_unlock(&a->mutex);
        pause_ms(150);
    }
    return NULL;
}

static const char SQL_LAST_NOTIFICATION_ID[] = "SELECT coalesce(max(id),0) AS id FROM notifications";
static const char SQL_PENDING_NOTIFICATIONS[] =
    "SELECT id,user_id,event,data_json FROM notifications WHERE id>? ORDER BY id LIMIT 100";

static void *event_loop(void *arg) {
    App *a = arg;
    pthread_mutex_lock(&a->mutex);
    cJSON *r = db_one(a, SQL_LAST_NOTIFICATION_ID, "");
    int64_t last = jint(r, "id");
    cJSON_Delete(r);
    pthread_mutex_unlock(&a->mutex);
    while (!stopping) {
        pthread_mutex_lock(&a->mutex);
        cJSON *pending = db_all(a, SQL_PENDING_NOTIFICATIONS, "i", (sqlite3_int64)last);
        pthread_mutex_unlock(&a->mutex);
        cJSON *row;
        cJSON_ArrayForEach(row, pending) {
            last = jint(row, "id");
            cJSON *event = cJSON_CreateObject();
            cJSON_AddStringToObject(event, "type", "EVENT");
            cJSON_AddStringToObject(event, "event", jstr(row, "event"));
            cJSON *data = cJSON_Parse(jstr(row, "data_json"));
            cJSON_AddItemToObject(event, "data", data ? data : cJSON_CreateObject());
            pthread_mutex_lock(&a->clients_mutex);
            for (Client *c = a->clients; c; c = c->next) {
                if (c->user_id != jint(row, "user_id"))
                    continue;
                pthread_mutex_lock(&a->mutex);
                int allowed = session_valid(a, c, time(NULL));
                pthread_mutex_unlock(&a->mutex);
                if (allowed && !send_json(c, event))
                    shutdown(c->fd, SHUT_RDWR);
            }
            pthread_mutex_unlock(&a->clients_mutex);
            cJSON_Delete(event);
        }
        cJSON_Delete(pending);
        pause_ms(100);
    }
    return NULL;
}

static const char MSG_INVALID_PORT[] = "Invalid port\n";
static const char MSG_USAGE[] = "Usage: %s [--db path] [--port 0..65535]\n";
static const char MSG_SODIUM_INIT_FAILED[] = "libsodium initialization failed\n";
static const char MSG_DB_INIT_FAILED[] = "Cannot initialize database\n";
static const char MSG_SOCKET[] = "socket";
static const char MSG_LISTEN[] = "listen/bind";
static const char MSG_WORKER_START_FAILED[] = "Worker startup failed\n";
static const char MSG_LISTENING[] = "LISTENING %u\n";

int main(int argc, char **argv) {
    const char *directory = getenv("APP_DATA_DIR");
    if (!directory || !*directory)
        directory = "data";
    char default_path[1024];
    snprintf(default_path, sizeof default_path, "%s/testing-app.sqlite3", directory);
    const char *path = default_path;
    int port = 5051;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--db") && i + 1 < argc)
            path = argv[++i];
        else if (!strcmp(argv[i], "--port") && i + 1 < argc) {
            char *tail;
            long v = strtol(argv[++i], &tail, 10);
            if (*tail || v < 0 || v > 65535) {
                fprintf(stderr, MSG_INVALID_PORT);
                return 2;
            }
            port = (int)v;
        } else {
            fprintf(stderr, MSG_USAGE, argv[0]);
            return 2;
        }
    }
    mkdir(directory, 0700);
    if (sodium_init() < 0) {
        fprintf(stderr, MSG_SODIUM_INIT_FAILED);
        return 1;
    }
    App a = {0};
    pthread_mutex_init(&a.mutex, NULL);
    pthread_mutex_init(&a.clients_mutex, NULL);
    a.running = 1;
    if (!db_init(&a, path)) {
        fprintf(stderr, MSG_DB_INIT_FAILED);
        return 1;
    }
    int fd = socket(AF_INET, SOCK_STREAM, 0), reuse = 1;
    if (fd < 0) {
        perror(MSG_SOCKET);
        return 1;
    }
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof reuse);
    struct sockaddr_in addr = {
        .sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_ANY), .sin_port = htons((uint16_t)port)};
    if (bind(fd, (struct sockaddr *)&addr, sizeof addr) || listen(fd, 64)) {
        perror(MSG_LISTEN);
        return 1;
    }
    socklen_t addrlen = sizeof addr;
    getsockname(fd, (struct sockaddr *)&addr, &addrlen);
    struct sigaction sa = {0};
    sa.sa_handler = stop_server;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);
    pthread_t timer, events;
    if (pthread_create(&timer, NULL, timer_loop, &a) || pthread_create(&events, NULL, event_loop, &a)) {
        fprintf(stderr, MSG_WORKER_START_FAILED);
        return 1;
    }
    printf(MSG_LISTENING, (unsigned)ntohs(addr.sin_port));
    fflush(stdout);
    while (!stopping) {
        struct pollfd p = {.fd = fd, .events = POLLIN};
        int ready = poll(&p, 1, 500);
        if (ready <= 0)
            continue;
        int client_fd = accept(fd, NULL, NULL);
        if (client_fd < 0)
            continue;
        struct timeval timeout = {.tv_sec = 2};
        setsockopt(client_fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof timeout);
        pthread_mutex_lock(&a.clients_mutex);
        int count = 0;
        for (Client *n = a.clients; n; n = n->next)
            count++;
        if (count >= 128) {
            pthread_mutex_unlock(&a.clients_mutex);
            close(client_fd);
            continue;
        }
        Client *c = calloc(1, sizeof *c);
        if (!c) {
            pthread_mutex_unlock(&a.clients_mutex);
            close(client_fd);
            continue;
        }
        c->app = &a;
        c->fd = client_fd;
        pthread_mutex_init(&c->write_mutex, NULL);
        c->next = a.clients;
        a.clients = c;
        pthread_t worker;
        if (pthread_create(&worker, NULL, serve, c)) {
            a.clients = c->next;
            close(client_fd);
            pthread_mutex_destroy(&c->write_mutex);
            free(c);
        } else
            pthread_detach(worker);
        pthread_mutex_unlock(&a.clients_mutex);
    }
    close(fd);
    pthread_join(timer, NULL);
    pthread_join(events, NULL);
    pthread_mutex_lock(&a.clients_mutex);
    for (Client *c = a.clients; c; c = c->next)
        shutdown(c->fd, SHUT_RDWR);
    pthread_mutex_unlock(&a.clients_mutex);
    for (;;) {
        pthread_mutex_lock(&a.clients_mutex);
        int empty = a.clients == NULL;
        pthread_mutex_unlock(&a.clients_mutex);
        if (empty)
            break;
        pause_ms(10);
    }
    sqlite3_close(a.db);
    pthread_mutex_destroy(&a.mutex);
    pthread_mutex_destroy(&a.clients_mutex);
    return 0;
}
