"""Actor boundaries select complete workspaces and permitted client commands.

Each actor owns its own use cases. Admin and Teacher do not inherit learner
participation. Server authorization still validates scope and ownership.
"""

from dataclasses import dataclass

COMMON = frozenset(
    {"QUESTION_POOL_STATS", "CHANGE_PASSWORD", "WHOAMI", "LOGOUT", "NOTIFICATIONS_LIST", "TOPICS_LIST"}
)
PUBLIC = frozenset({"PING", "HEALTH", "REGISTER", "LOGIN", "AUTH_RESUME"})


@dataclass(frozen=True)
class ActorBoundary:
    role: str
    screens: tuple
    commands: frozenset

    def permits(self, command):
        return command in PUBLIC or command in COMMON or command in self.commands

    def build(self, app):
        for renderer in self.screens:
            getattr(app, renderer)()


class AdminBoundary(ActorBoundary):
    def __init__(self):
        super().__init__(
            "ADMIN",
            (
                "_system_tab",
                "_accounts_tab",
                "_topics_tab",
                "_question_tab",
                "_audit_tab",
                "_notifications_tab",
            ),
            frozenset(
                {
                    "QUESTION_DEACTIVATE",
                    "SYSTEM_STATS",
                    "ACCOUNTS_LIST",
                    "ACCOUNT_ROLE_SET",
                    "ACCOUNT_ACTIVE_SET",
                    "AUDIT_LIST",
                    "TRACES_LIST",
                    "TOPIC_CREATE",
                    "QUESTION_CREATE",
                    "QUESTION_LIST",
                    "QUESTION_REVIEW",
                }
            ),
        )


class TeacherBoundary(ActorBoundary):
    def __init__(self):
        super().__init__(
            "TEACHER",
            (
                "_class_tab",
                "_homework_tab",
                "_room_tab",
                "_question_tab",
                "_history_tab",
                "_statistics_tab",
                "_notifications_tab",
            ),
            frozenset(
                {
                    "CLASS_REMOVE",
                    "CLASS_REJECT",
                    "CLASS_CREATE",
                    "CLASS_LIST",
                    "CLASS_MEMBERS",
                    "CLASS_ADD",
                    "CLASS_APPROVE",
                    "USERS_LIST",
                    "HOMEWORK_CREATE",
                    "HOMEWORK_LIST",
                    "HOMEWORK_RESULTS",
                    "HOMEWORK_RELEASE",
                    "BLUEPRINT_PREVIEW",
                    "ROOM_UPDATE_BLUEPRINT",
                    "ROOM_CREATE",
                    "ROOM_LIST",
                    "ROOM_DETAIL",
                    "ROOM_START",
                    "ROOM_END",
                    "ROOM_RESULTS",
                    "QUESTION_CREATE",
                    "QUESTION_LIST",
                    "HISTORY",
                    "ATTEMPT_RESULT",
                    "STATISTICS",
                }
            ),
        )


class StudentBoundary(ActorBoundary):
    def __init__(self):
        super().__init__(
            "STUDENT",
            (
                "_practice_tab",
                "_room_tab",
                "_class_tab",
                "_homework_tab",
                "_history_tab",
                "_statistics_tab",
                "_attempt_tab",
                "_notifications_tab",
            ),
            frozenset(
                {
                    "CLASS_LEAVE",
                    "CLASS_LIST",
                    "CLASS_JOIN",
                    "BLUEPRINT_PREVIEW",
                    "ROOM_UPDATE_BLUEPRINT",
                    "ROOM_CREATE",
                    "ROOM_LIST",
                    "ROOM_DETAIL",
                    "ROOM_JOIN",
                    "ROOM_START",
                    "ROOM_END",
                    "ROOM_RESULTS",
                    "PRACTICE_START",
                    "PRACTICE_ABANDON",
                    "HOMEWORK_LIST",
                    "HOMEWORK_START",
                    "ATTEMPT_GET",
                    "ANSWER_SET",
                    "ATTEMPT_SUBMIT",
                    "ATTEMPT_RESULT",
                    "HISTORY",
                    "STATISTICS",
                }
            ),
        )


def boundary_for(role):
    factory = {"ADMIN": AdminBoundary, "TEACHER": TeacherBoundary, "STUDENT": StudentBoundary}.get(role)
    return factory() if factory else None
