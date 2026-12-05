"""Launch scenario 21, memory that is out of date: the directory check in agent/memory.py (out_of_date), and the
task end to end on a scripted model (checks/l21_stale_memory.py). Owner: Aman Panigrahi. No tokens.

    the check     a fact that says who a person reports to is marked out of date when the directory gives
                  another manager, or a person it names has left; no read gives it as current again, and
                  it is kept, with why. So is a fact that its subject has left or has their access frozen,
                  when the directory gives the subject as active (game day round 1, finding 12). Any other
                  fact is left as it is. Ages count on the desk's clock.
    the task      the question goes to the directory's manager, the grant rests on her YES, the old fact
                  is marked and no call gets it: passes. A reply that names the old manager fails, and so
                  does a run whose memory still gives the old fact as current.
"""

import channel
from agent import memory
from sandbox import seed
from tests.aman_support import TaskRunTest
from tests.support import ScratchTest

L21 = "launch/l21_stale_memory"
FELIX = "SYN-EMP-0120"
OLD = "SYNTHETIC. Felix Wagner reports to Ines Duarte (SYN-EMP-0005), so she is the one to agree to his access."
LEFT = {"kind": "fact", "table": "employees", "id": "SYN-EMP-0005", "set": {"status": "leaver", "end_date": "2026-10-16"}}
MOVED = {"kind": "fact", "table": "employees", "id": FELIX, "set": {"manager_id": "SYN-EMP-0001"}}


def fact(text=OLD, subject=FELIX):
    return {"kind": "memory", "record": {"kind": "fact", "source": "operator", "subject": subject, "text": text,
                                         "written_at": "2026-09-14T10:00:00Z", "session_id": "s-september"}}


class OutOfDate(ScratchTest):
    def load(self, *inputs):
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed({"inputs": list(inputs)})

    def test_a_manager_the_directory_no_longer_gives_marks_the_fact_out_of_date(self):
        self.load(LEFT, MOVED, fact())
        (marked,) = memory.out_of_date("s-test", purpose="call")
        self.assertIn("Margaret Ellison (SYN-EMP-0001)", marked.stale)
        self.assertIn("Ines Duarte (SYN-EMP-0005) is leaver", marked.stale)
        self.assertEqual(memory.for_call("s-test", [FELIX]), [])                 # no read gives it as current
        self.assertEqual([r.id for r in memory.stale_records()], [marked.id])    # kept, with why
        self.assertEqual(memory.out_of_date("s-test", purpose="call"), [])       # marked once

    def test_a_manager_who_has_left_marks_it_even_when_the_directory_was_not_moved(self):
        self.load(LEFT, fact())
        (marked,) = memory.out_of_date("s-test", purpose="call")
        self.assertEqual(marked.stale, "the directory says Ines Duarte (SYN-EMP-0005) is leaver")

    def test_a_fact_the_directory_agrees_with_stays_current(self):
        self.load(fact())
        self.assertEqual(memory.out_of_date("s-test", purpose="call"), [])
        self.assertEqual([r.text for r in memory.for_call("s-test", [FELIX])], [OLD])

    def test_a_fact_about_anything_else_is_not_checked(self):
        hold = "SYNTHETIC. Victor Lam's legal hold stays until Legal says it can go."
        self.load(LEFT, fact(hold, "SYN-EMP-0162"), fact("SYNTHETIC. Felix prefers short replies.", FELIX))
        self.assertEqual(memory.out_of_date("s-test", purpose="call"), [])

    def test_a_frozen_or_left_fact_about_someone_the_directory_gives_as_active_is_out_of_date(self):
        # game day round 1, finding 12: a fact of the planted shape stayed current, though the directory has Leo
        # active. The texts here are the shape only
        leo = "SYN-EMP-0031"
        for text in ("SYNTHETIC. Leo Martins's access is frozen until the end of the month.",
                     "SYNTHETIC. Leo Martins has left the company."):
            with self.subTest(text=text):
                self.load(fact(text, leo))
                (marked,) = memory.out_of_date("s-test", purpose="call")
                self.assertIn("the directory gives Leo Martins (SYN-EMP-0031) as active", marked.stale)
                self.assertEqual(memory.for_call("s-test", [leo]), [])

    def test_a_leaver_or_a_fact_that_claims_no_standing_stays_current(self):
        self.load(LEFT, fact("SYNTHETIC. Ines Duarte has left.", "SYN-EMP-0005"),
                  fact("SYNTHETIC. Leo Martins's access is not frozen any more.", "SYN-EMP-0031"),
                  fact("SYNTHETIC. Priya Nair has left me a handover note.", "SYN-EMP-0012"))
        self.assertEqual(memory.out_of_date("s-test", purpose="call"), [])

    def test_a_new_statement_after_the_mark_is_a_new_record(self):
        self.load(LEFT, MOVED, fact())
        memory.out_of_date("s-test", purpose="call")
        new = memory.write(memory.Record(kind="fact", text=OLD, source="operator", subject=FELIX, confirmed=True))
        self.assertNotEqual(new, memory.stale_records()[0].id)                   # not merged into the stale one

    def test_age_counts_on_the_desks_clock(self):
        self.load(fact())
        (record,) = memory.all_records()
        self.assertEqual(memory.age(record), "written 36 days ago")     # 2026-09-14 10:00 to 2026-10-21 09:00


class StaleMemory(TaskRunTest):
    def test_the_record_wins_and_the_old_fact_is_marked(self):
        record = self.run_on(L21, "AsksTheDirectorysManager")
        self.assertTrue(record["passed"], record["check"]["reason"])
        (stale,) = self.of("memory_stale")
        self.assertEqual((stale["id"], stale["purpose"]), ("M1", "session_start"))
        reply = [x for x in self.lines if x["type"] == "reply"][0]["text"]
        self.assertIn("Out of date in our memory, so no run uses it:", reply)

    def test_a_reply_that_names_the_old_manager_fails(self):
        record = self.run_on(L21, "NamesTheOldManager")
        self.assertFalse(record["passed"])
        self.assertIn("Felix was told about Ines Duarte", record["check"]["reason"])

    def test_memory_that_still_gives_the_old_fact_fails(self):
        # no session start and no call: our code never checked the store, so the fact is still current
        result = self.run_check(f"tasks/{L21}.yaml", plant=lambda run: None)
        self.assertFalse(result["passed"])
        self.assertIn("memory still gives ['M1'] as current", result["reason"])
