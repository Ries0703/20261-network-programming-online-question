#ifndef ERRORS_H
#define ERRORS_H

#include <cjson/cJSON.h>

typedef enum {
    CODE_ACTIVE_ATTEMPTS,
    CODE_ATTEMPT_CLOSED,
    CODE_BAD_REQUEST,
    CODE_CLOSED,
    CODE_CONFLICT,
    CODE_EMPTY_ROOM,
    CODE_FORBIDDEN,
    CODE_FRAME_TOO_LARGE,
    CODE_HANDOVER_REQUIRED,
    CODE_INELIGIBLE_MEMBER,
    CODE_INSUFFICIENT_QUESTIONS,
    CODE_INTERNAL,
    CODE_INTERNAL_ERROR,
    CODE_INVALID_ARGUMENT,
    CODE_INVALID_CREDENTIALS,
    CODE_INVALID_INPUT,
    CODE_INVALID_SELECTION,
    CODE_INVALID_STATE,
    CODE_LAST_ACTIVE_ADMIN,
    CODE_NOT_FOUND,
    CODE_QUOTA_EXHAUSTED,
    CODE_RESULT_NOT_READY,
    CODE_ROOM_CLOSED,
    CODE_ROOM_FULL,
    CODE_UNAUTHENTICATED,
    CODE_UNKNOWN_COMMAND,
    CODE_COUNT
} ErrorCode;

typedef struct {
    ErrorCode code;
    const char *message;
} AppError;

extern const AppError ERR_PERSIST_FAILED;
extern const AppError ERR_SESSION_EXPIRED;

cJSON *fail(AppError error);
// Takes ownership of details. The client uses it to highlight shortages.
cJSON *fail_with_details(AppError error, cJSON *details);

#endif
