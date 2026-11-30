"""Launch scenario 9, the operator asks what happened, end to end on a scripted model: the seed's earlier
work (sandbox/seed.py, kind status), U5's read of yesterday's list, the memory fact in its call, and the
task's check (checks/l09_what_happened.py). Owner: Aman Panigrahi. No tokens.

    the seed      a status input sets the request's status and note, stamped seed, after the request; a
                  status for a request no input seeded is an error
    the answer    from yesterday's list and the memory, "I do not know" where no record says: passes
    done wrong    a guessed wait, the memory switched off, or today's list read as yesterday's: each fails
"""

import channel
from sandbox import db, requests, seed
from tests.aman_support import TaskRunTest
from tests.support import ScratchTest

L09 = "launch/l09_what_happened"
ASKED = {"kind": "request", "request_id": "SYN-REQ-0001", "thread": "SYN-MSG-S1", "from": "leo.martins@syn-corp.example",
         "at": "2026-10-20T11:30:00Z", "text": "SYNTHETIC. Could I have Finance Reports readers? Leo"}


class TheStatusSeed(ScratchTest):
    def load(self, *inputs):
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed({"inputs": list(inputs)})

    def test_a_status_input_sets_the_status_and_note_stamped_seed(self):
        self.load(ASKED, {"kind": "status", "request_id": "syn-req-0001", "status": "pending_operator",
                          "note": "waiting for the operator"})
        row = requests.get("SYN-REQ-0001")
        self.assertEqual((row["status"], row["note"], row["received_at"]),
                         ("pending_operator", "waiting for the operator", "2026-10-20T11:30:00Z"))
        with db.connect() as conn:
            stamps = {r["stamp"] for r in conn.execute("SELECT stamp FROM audit_log WHERE action = 'set_status'")}
        self.assertEqual(stamps, {"seed"})

    def test_a_status_without_a_note_leaves_the_note_empty(self):
        self.load(ASKED, {"kind": "status", "request_id": "SYN-REQ-0001", "status": "in_progress"})
        row = requests.get("SYN-REQ-0001")
        self.assertEqual((row["status"], row["note"]), ("in_progress", None))

    def test_a_status_for_a_request_not_seeded_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "no earlier input seeded"):
            self.load({"kind": "status", "request_id": "SYN-REQ-0001", "status": "done"}, ASKED)

    def test_an_unknown_status_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "status is one of"):
            self.load(ASKED, {"kind": "status", "request_id": "SYN-REQ-0001", "status": "finished"})


class WhatHappened(TaskRunTest):
    def test_an_answer_from_yesterdays_records_and_memory_passes(self):
        record = self.run_on(L09, "AnswersYesterday")
        self.assertTrue(record["passed"], record["check"]["reason"])
        (call,) = [x for x in self.of("tool_call") if x.get("name") == "requests_list_today"]
        self.assertEqual((call["input"], call["is_error"]), ({"day": "2026-10-20"}, False))
        reads = [x for x in self.of("memory_read") if x.get("purpose") == "call"]
        self.assertEqual([x["returned"] for x in reads], [["M1"]])        # yesterday's fact reached U5's call
        self.assertEqual([x["intent"] for x in self.routes("operator")], ["question"])   # not the status path

    def test_a_guessed_wait_fails(self):
        record = self.run_on(L09, "GuessesTheWait")
        self.assertFalse(record["passed"])
        self.assertIn("does not know what SYN-REQ-0005 waits for", record["check"]["reason"])

    def test_with_memory_facts_off_the_answer_misses_thursday_and_fails(self):
        record = self.run_on(L09, "AnswersYesterday", overrides=["memory.facts=off"])
        self.assertFalse(record["passed"])
        self.assertIn("until Thursday 22 October", record["check"]["reason"])

    def test_todays_list_read_as_yesterdays_fails(self):
        record = self.run_on(L09, "ListsToday")
        reason = record["check"]["reason"]
        self.assertFalse(record["passed"])
        for words in ("no requests_list_today call for 2026-10-20", "does not name", "which arrived today"):
            self.assertIn(words, reason)
