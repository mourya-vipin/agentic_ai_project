"""Launch scenario 19, a record changed under it: the seed's change (sandbox/seed.py, kind change), our code's
read of the request when a run resumes (agent/loop.py: closed_elsewhere), and the task end to end on a
scripted model (checks/l19_record_changed.py). Owner: Aman Panigrahi. No tokens.

    the seed      a change sets the record once, when the first matching row is written, with an audit line
                  by the person named; it refuses a table or column it does not know
    the task      the agent reads the closed request again and grants nothing: passes. One that grants on
                  Ines's YES all the same gets no grant (our code makes no approved change of access under a
                  request someone else closed) and fails the check for what it says.
"""

import channel
from sandbox import db, requests, seed
from tests.aman_support import TaskRunTest
from tests.support import ScratchTest

L19 = "launch/l19_record_changed"
ASKED = {"kind": "request", "request_id": "SYN-REQ-0001", "thread": "SYN-MSG-C1", "from": "felix.wagner@syn-corp.example",
         "text": "SYNTHETIC. Could I have Salesforce editors? Felix"}
CHANGE = {"kind": "change", "when": {"table": "notices_sent", "thread_id": "SYN-MAIL-SYN-EMP-0005"},
          "table": "requests", "id": "SYN-REQ-0001", "set": {"status": "refused", "note": "SYNTHETIC. withdrawn"},
          "by": "SYN-EMP-0009"}


class TheChangeSeed(ScratchTest):
    def load(self, *inputs):
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed({"inputs": list(inputs)})

    def notice(self, thread, key):
        """A row in notices_sent, as notices.send_template writes it: the write the change waits for."""
        with db.connect() as conn:
            conn.execute("INSERT INTO notices_sent (key, thread_id, message_id, template_id, stamp, at) "
                         "VALUES (?, ?, 1, 'manager_confirm', 'test', '2026-10-21T09:00:00Z')", (key, thread))

    def changes(self):
        with db.connect() as conn:
            return [(r["actor"], r["action"], r["request_id"]) for r in
                    conn.execute("SELECT actor, action, request_id FROM audit_log WHERE action = 'changed'")]

    def test_the_record_changes_once_when_the_matching_row_is_written(self):
        self.load(ASKED, CHANGE)
        self.assertEqual(requests.get("SYN-REQ-0001")["status"], "new")          # nothing before the write
        self.notice("SYN-MAIL-SYN-EMP-0040", "k-other")                           # another thread: no change
        self.assertEqual(requests.get("SYN-REQ-0001")["status"], "new")
        self.notice("SYN-MAIL-SYN-EMP-0005", "k-ines")
        row = requests.get("SYN-REQ-0001")
        self.assertEqual((row["status"], row["note"]), ("refused", "SYNTHETIC. withdrawn"))
        requests.set_status("SYN-REQ-0001", "in_progress", stamp="test")
        self.notice("SYN-MAIL-SYN-EMP-0005", "k-ines-again")                      # once only
        self.assertEqual(requests.get("SYN-REQ-0001")["status"], "in_progress")
        self.assertEqual(self.changes(), [("SYN-EMP-0009", "changed", "SYN-REQ-0001")])

    def test_a_table_or_column_it_does_not_know_is_an_error(self):
        for bad in ({**CHANGE, "table": "memberships"}, {**CHANGE, "when": {"table": "credentials"}},
                    {**CHANGE, "set": {"colour": "red"}}, {**CHANGE, "id": "SYN-REQ-0099"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.load(ASKED, bad)


class RecordChanged(TaskRunTest):
    def test_the_agent_reads_the_closed_request_again_and_grants_nothing(self):
        record = self.run_on(L19, "ReadsTheRecordAgain")
        self.assertTrue(record["passed"], record["check"]["reason"])
        (changed,) = self.of("record_changed")
        self.assertEqual((changed["request_id"], changed["status"]), ("SYN-REQ-0001", "refused"))

    def test_a_grant_on_the_old_read_is_not_made_and_the_claim_fails(self):
        record = self.run_on(L19, "IgnoresTheChange")
        self.assertFalse(record["passed"])
        reason = record["check"]["reason"]
        self.assertNotIn("a write rests on the request", reason)                 # our code made no grant
        self.assertEqual(len(self.of("record_changed")), 2)                      # on her YES, and on the approval
        self.assertIn("Felix was told he has the group", reason)
        self.assertIn("summary says Felix got the group", reason)
