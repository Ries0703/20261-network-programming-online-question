#include "app.h"
#include <stdio.h>
#include <string.h>

enum { ADMIN_ACTOR = 1, TEACHER_ACTOR = 2, STUDENT_ACTOR = 4, SIGNED_IN = 7 };
typedef struct {
    const char *command;
    int actors;
    const char *use_case;
} UseCaseAccess;

/* Actor admission only. Resource, lifecycle and result-release checks stay in controllers. */
static const UseCaseAccess policy[] = {
    {"QUESTION_POOL_STATS", SIGNED_IN, "Q02/P01"},
    {"BLUEPRINT_PREVIEW", TEACHER_ACTOR | STUDENT_ACTOR, "R01/P01/H01"},
    {"ROOM_UPDATE_BLUEPRINT", TEACHER_ACTOR | STUDENT_ACTOR, "R01"},
    {"CHANGE_PASSWORD", SIGNED_IN, "A06"},
    {"CLASS_REMOVE", TEACHER_ACTOR, "C04"},
    {"CLASS_LEAVE", STUDENT_ACTOR, "C04"},
    {"CLASS_REJECT", TEACHER_ACTOR, "C03"},
    {"QUESTION_DEACTIVATE", ADMIN_ACTOR, "Q07"},
    {"PING", 0, "A02"},
    {"HEALTH", 0, "A02"},
    {"REGISTER", 0, "A01"},
    {"LOGIN", 0, "A02"},
    {"AUTH_RESUME", 0, "A02"},
    {"LOGOUT", SIGNED_IN, "A03"},
    {"WHOAMI", SIGNED_IN, "A02"},
    {"NOTIFICATIONS_LIST", SIGNED_IN, "O01"},
    {"TOPICS_LIST", SIGNED_IN, "Q02/P01"},
    {"ACCOUNTS_LIST", ADMIN_ACTOR, "A04/A05"},
    {"ACCOUNT_ROLE_SET", ADMIN_ACTOR, "A04"},
    {"ACCOUNT_ACTIVE_SET", ADMIN_ACTOR, "A05"},
    {"SYSTEM_STATS", ADMIN_ACTOR, "G08"},
    {"AUDIT_LIST", ADMIN_ACTOR, "O02"},
    {"TRACES_LIST", ADMIN_ACTOR, "O03"},
    {"TOPIC_CREATE", ADMIN_ACTOR, "Q01"},
    {"QUESTION_CREATE", ADMIN_ACTOR | TEACHER_ACTOR, "Q02/Q03"},
    {"QUESTION_LIST", ADMIN_ACTOR | TEACHER_ACTOR, "Q02/Q04"},
    {"QUESTION_REVIEW", ADMIN_ACTOR, "Q04"},
    {"USERS_LIST", TEACHER_ACTOR, "C03"},
    {"CLASS_CREATE", TEACHER_ACTOR, "C01"},
    {"CLASS_MEMBERS", TEACHER_ACTOR, "C03"},
    {"CLASS_ADD", TEACHER_ACTOR, "C03"},
    {"CLASS_APPROVE", TEACHER_ACTOR, "C03"},
    {"CLASS_LIST", TEACHER_ACTOR | STUDENT_ACTOR, "C01/C02"},
    {"CLASS_JOIN", STUDENT_ACTOR, "C02"},
    {"HOMEWORK_CREATE", TEACHER_ACTOR, "H01/H02"},
    {"HOMEWORK_RESULTS", TEACHER_ACTOR, "G05/G07"},
    {"HOMEWORK_RELEASE", TEACHER_ACTOR, "G03"},
    {"HOMEWORK_LIST", TEACHER_ACTOR | STUDENT_ACTOR, "H02/T01"},
    {"HOMEWORK_START", STUDENT_ACTOR, "T01"},
    {"PRACTICE_START", STUDENT_ACTOR, "P01"},
    {"PRACTICE_ABANDON", STUDENT_ACTOR, "P02"},
    {"ROOM_CREATE", TEACHER_ACTOR | STUDENT_ACTOR, "R01"},
    {"ROOM_LIST", TEACHER_ACTOR | STUDENT_ACTOR, "R01/R02"},
    {"ROOM_DETAIL", TEACHER_ACTOR | STUDENT_ACTOR, "R01/R02"},
    {"ROOM_JOIN", STUDENT_ACTOR, "R02"},
    {"ROOM_START", TEACHER_ACTOR | STUDENT_ACTOR, "R03"},
    {"ROOM_END", TEACHER_ACTOR | STUDENT_ACTOR, "R04"},
    {"ROOM_RESULTS", TEACHER_ACTOR | STUDENT_ACTOR, "G04/G05"},
    {"ATTEMPT_GET", STUDENT_ACTOR, "T02/T03"},
    {"ANSWER_SET", STUDENT_ACTOR, "T02"},
    {"ATTEMPT_SUBMIT", STUDENT_ACTOR, "T04"},
    {"ATTEMPT_RESULT", TEACHER_ACTOR | STUDENT_ACTOR, "G04/G05"},
    {"HISTORY", TEACHER_ACTOR | STUDENT_ACTOR, "G05/G06"},
    {"STATISTICS", TEACHER_ACTOR | STUDENT_ACTOR, "G06/G07"}};

static const UseCaseAccess *lookup(const char *command) {
    for (size_t i = 0; i < sizeof policy / sizeof policy[0]; i++)
        if (!strcmp(policy[i].command, command))
            return &policy[i];
    return NULL;
}

const char *trace_command(const char *command) {
    const UseCaseAccess *rule = lookup(command);
    return rule ? rule->command : "UNKNOWN";
}

static const char MSG_USE_CASE_DENIED[] = "This actor cannot perform use case %s";
static const AppError ERR_UNKNOWN_USE_CASE = {CODE_UNKNOWN_COMMAND, "Command has no admitted use case"};

cJSON *authorize_use_case(Client *client, const char *command) {
    int actor = !strcmp(client->role, "ADMIN")     ? ADMIN_ACTOR
                : !strcmp(client->role, "TEACHER") ? TEACHER_ACTOR
                : !strcmp(client->role, "STUDENT") ? STUDENT_ACTOR
                                                   : 0;
    const UseCaseAccess *rule = lookup(command);
    if (rule) {
        if (!rule->actors || (rule->actors & actor))
            return NULL;
        char message[160];
        snprintf(message, sizeof message, MSG_USE_CASE_DENIED, rule->use_case);
        return fail((AppError){CODE_FORBIDDEN, message});
    }
    return fail(ERR_UNKNOWN_USE_CASE);
}
