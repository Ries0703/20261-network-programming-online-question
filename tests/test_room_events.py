from api_client import ServerCase


class RoomEventTests(ServerCase):
    def test_join_notifies_owner_and_joined_student_after_commit(self):
        teacher = self.client(user="teacher")
        student = self.client(user="student1")
        room = teacher.call(
            "ROOM_CREATE",
            title="Roster changes",
            question_count=1,
            duration_seconds=30,
            privacy="PUBLIC",
            capacity=3,
        )
        room_id = room["assessment_id"]
        student.call("ROOM_JOIN", assessment_id=room_id)
        events = teacher.call("NOTIFICATIONS_LIST")["items"]
        joined = [
            row
            for row in events
            if row["event"] == "ROOM_MEMBER_JOINED" and row["data"]["assessment_id"] == room_id
        ]
        self.assertEqual(len(joined), 1, "Owner needs an actual committed roster event")
        self.assertEqual(joined[0]["data"]["member_count"], 1)
        student.call("ROOM_JOIN", assessment_id=room_id)
        events = teacher.call("NOTIFICATIONS_LIST")["items"]
        self.assertEqual(len([row for row in events if row["event"] == "ROOM_MEMBER_JOINED"]), 1)
