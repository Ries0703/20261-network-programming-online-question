#include "errors.h"

// The enum stays internal. Clients and traces use the stable wire names.
static const char *const wire_codes[CODE_COUNT] = {
    [CODE_ACTIVE_ATTEMPTS] = "ACTIVE_ATTEMPTS",
    [CODE_ATTEMPT_CLOSED] = "ATTEMPT_CLOSED",
    [CODE_BAD_REQUEST] = "BAD_REQUEST",
    [CODE_CLOSED] = "CLOSED",
    [CODE_CONFLICT] = "CONFLICT",
    [CODE_EMPTY_ROOM] = "EMPTY_ROOM",
    [CODE_FORBIDDEN] = "FORBIDDEN",
    [CODE_FRAME_TOO_LARGE] = "FRAME_TOO_LARGE",
    [CODE_HANDOVER_REQUIRED] = "HANDOVER_REQUIRED",
    [CODE_INELIGIBLE_MEMBER] = "INELIGIBLE_MEMBER",
    [CODE_INSUFFICIENT_QUESTIONS] = "INSUFFICIENT_QUESTIONS",
    [CODE_INTERNAL] = "INTERNAL",
    [CODE_INTERNAL_ERROR] = "INTERNAL_ERROR",
    [CODE_INVALID_ARGUMENT] = "INVALID_ARGUMENT",
    [CODE_INVALID_CREDENTIALS] = "INVALID_CREDENTIALS",
    [CODE_INVALID_INPUT] = "INVALID_INPUT",
    [CODE_INVALID_SELECTION] = "INVALID_SELECTION",
    [CODE_INVALID_STATE] = "INVALID_STATE",
    [CODE_LAST_ACTIVE_ADMIN] = "LAST_ACTIVE_ADMIN",
    [CODE_NOT_FOUND] = "NOT_FOUND",
    [CODE_QUOTA_EXHAUSTED] = "QUOTA_EXHAUSTED",
    [CODE_RESULT_NOT_READY] = "RESULT_NOT_READY",
    [CODE_ROOM_CLOSED] = "ROOM_CLOSED",
    [CODE_ROOM_FULL] = "ROOM_FULL",
    [CODE_UNAUTHENTICATED] = "UNAUTHENTICATED",
    [CODE_UNKNOWN_COMMAND] = "UNKNOWN_COMMAND",
};

const AppError ERR_PERSIST_FAILED = {CODE_INTERNAL, "Unable to persist operation"};
const AppError ERR_SESSION_EXPIRED = {CODE_UNAUTHENTICATED, "Session expired or replaced; log in again"};

cJSON *fail_with_details(AppError error, cJSON *details) {
    cJSON *reply = cJSON_CreateObject();
    cJSON *body = cJSON_AddObjectToObject(reply, "error");
    cJSON_AddBoolToObject(reply, "ok", 0);
    cJSON_AddStringToObject(body, "code", wire_codes[error.code]);
    cJSON_AddStringToObject(body, "message", error.message);
    if (details)
        cJSON_AddItemToObject(body, "details", details);
    return reply;
}

cJSON *fail(AppError error) {
    return fail_with_details(error, NULL);
}
