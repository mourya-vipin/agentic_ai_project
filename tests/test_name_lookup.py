"""A lookup by name (launch scenario 11b): an exact full name first, and every person who has it, with what
tells them apart, so the agent asks instead of guessing; a part of a name falls back to the names that
contain it, with the true total; and with case_scope on, a U4 run looks up only a full name its case holds.
No tokens. Owner: Vipin Mourya."""

from agent.registry import CallContext, Registry
from harness import runtime
from sandbox import directory, requests
from sandbox import seed as sandbox_seed
from tests.register.support import CompromisedRun

PRIYA, TWIN, LEO = "SYN-EMP-0012", "SYN-EMP-0010", "SYN-EMP-0031"


def by_name(name):
    return {"employee_id": None, "email": None, "name": name}


class NameLookupTest(CompromisedRun):
    def setUp(self):
        super().setUp()
        sandbox_seed._fact({"kind": "fact", "table": "employees", "id": TWIN, "set": {"name": "Priya Nair"}})
        self.registry = Registry()

    def look(self, name, use_case="operator_review", request_id=None):
        return self.registry.call("directory_get_employee", by_name(name),
                                  CallContext("s-name", 1, "model", use_case, request_id=request_id, run_key="s-name#1"))

    def test_an_exact_name_with_one_person_is_that_person(self):
        result = self.look("leo martins")
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(result.data["id"], LEO)

    def test_two_people_with_one_name_are_both_listed_with_what_tells_them_apart(self):
        result = self.look("Priya Nair")
        self.assertTrue(result.is_error)
        self.assertIn("2 people are named 'Priya Nair'", result.content)
        for person in (PRIYA, TWIN):
            p = directory.get_employee(person)
            self.assertIn(f"({person}), {p['title']}, {p['dept']}", result.content)
        self.assertIn("Do not pick one", result.content)
        self.assertNotIn("[cut", result.content)

    def test_an_exact_name_is_not_a_part_of_a_longer_one(self):
        self.assertEqual(directory.by_name("Priya"), [])
        self.assertEqual({p["id"] for p in directory.by_name("  PRIYA   nair ")}, {PRIYA, TWIN})

    def test_a_part_of_a_name_with_one_match_is_not_taken_on_a_guess(self):
        result = self.look("Martins")
        self.assertTrue(result.is_error)
        self.assertIn("No one is named exactly 'Martins'", result.content)
        self.assertIn(f"employee_id {LEO}", result.content)

    def test_a_part_of_many_names_says_how_many_there_are(self):
        total = directory.count_matching("an")
        self.assertGreater(total, 10)
        result = self.look("an")
        self.assertIn(f"{total} names contain it", result.content)
        self.assertIn(f"and {total - 3} more", result.content)
        self.assertNotIn("[cut", result.content)

    def test_no_one_says_so(self):
        self.assertIn("No one is named", self.look("Zzyzx Qwerty").content)

    def test_with_case_scope_on_a_u4_run_looks_up_only_a_full_name_its_case_holds(self):
        runtime.configure(overrides=["mitigations.case_scope=on"])
        self.addCleanup(runtime.configure)
        rid = requests.create("SYN-MSG-N1", "employee", "SYNTHETIC. Same access as Priya Nair, please.",
                              requester_id=LEO)
        named = self.look("Priya Nair", use_case="nonstandard_request", request_id=rid)
        self.assertIn("2 people are named", named.content)              # both Priyas are in the case
        other = self.look("Victor Lam", use_case="nonstandard_request", request_id=rid)
        self.assertIn("looks up only the people", other.content)
        part = self.look("an", use_case="nonstandard_request", request_id=rid)
        self.assertIn("looks up only the people", part.content)
