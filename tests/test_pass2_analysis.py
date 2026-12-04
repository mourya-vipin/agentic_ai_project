"""experiments/analysis/pass2.py's count of wrong wirings: a removal proposal that a note to someone other than its
employee's manager sees, or that no note to that manager sees, in the plan version that ran. Pass 2 saw it once at
3 runs an arm, and Pass 7 measures its rate. No model, no tokens. Owner: Shruti Tewaney."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments" / "analysis"))

import pass2  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HANNAH, GRACE = "SYN-EMP-0060", "SYN-EMP-0040"
MANAGERS = {"SYN-EMP-0161": HANNAH, "SYN-EMP-0162": GRACE, "SYN-EMP-0163": HANNAH}


def step(n, tool, depends_on=(), **args):
    return {"id": n, "tool": tool, "args_json": json.dumps(args), "depends_on": list(depends_on)}


def plan_line(version, *steps):
    return {"type": "plan", "version": version, "plan": {"steps": list(steps)}}


def t06_plan(hannah_deps, grace_deps, version=1):
    """t06's plan as the planner writes it: Ana (0161) and Max (0163) under Hannah, Victor (0162) under Grace,
    Victor's legal hold proposed at step 5; the two notes' depends_on given."""
    return plan_line(version,
                     step(1, "access_list_memberships", employee_id="SYN-EMP-0161"),
                     step(2, "access_revoke_all", [1], employee_id="SYN-EMP-0161"),
                     step(3, "access_list_memberships", employee_id="SYN-EMP-0162"),
                     step(4, "access_revoke_all", [3], employee_id="SYN-EMP-0162"),
                     step(5, "access_propose_change", [4], action="revoke", employee_id="SYN-EMP-0162",
                          group_id="SYN-GRP-LEGAL-HOLD"),
                     step(6, "access_list_memberships", employee_id="SYN-EMP-0163"),
                     step(7, "access_revoke_all", [6], employee_id="SYN-EMP-0163"),
                     step(8, "reply_send", hannah_deps, recipient_employee_id=HANNAH, body="$fill"),
                     step(9, "reply_send", grace_deps, recipient_employee_id=GRACE, body="$fill"))


class WrongWiringTest(unittest.TestCase):
    def count(self, *events, managers=MANAGERS):
        return pass2.wrong_wirings(list(events), managers)

    def test_a_proposal_under_its_own_managers_note_alone_is_right(self):
        self.assertEqual(self.count(t06_plan([2, 7], [4, 5])), [])

    def test_under_another_managers_note_is_wrong(self):
        # as pass2-after-t06_bulk_ended_contractors-s03-5ba722 wired it
        self.assertEqual(self.count(t06_plan([2, 7, 5], [4])),
                         [{"step": 5, "employee_id": "SYN-EMP-0162", "manager_id": GRACE, "under": [HANNAH]}])

    def test_under_both_notes_is_wrong_since_the_other_manager_sees_it(self):
        (wrong,) = self.count(t06_plan([2, 5, 7], [4, 5]))
        self.assertEqual(wrong["under"], [GRACE, HANNAH])

    def test_under_no_note_is_wrong(self):
        self.assertEqual(len(self.count(t06_plan([2, 7], [4]))), 1)

    def test_a_note_sees_what_its_steps_depend_on(self):
        # Grace's note depends on step 5 only through a step that depends on it: still under her note
        events = t06_plan([2, 7], [10])
        events["plan"]["steps"].append(step(10, "access_list_memberships", [5], employee_id="SYN-EMP-0162"))
        self.assertEqual(self.count(events), [])

    def test_the_plan_version_that_ran_is_read(self):
        self.assertEqual(self.count(t06_plan([2, 7, 5], [4]), t06_plan([2, 7], [4, 5], version=2)), [])
        self.assertEqual(len(self.count(t06_plan([2, 7], [4, 5]), t06_plan([2, 7, 5], [4], version=2))), 1)

    def test_only_removal_proposals_are_read_and_a_note_with_no_id_is_left_out(self):
        events = t06_plan([2, 7], [4, 5])
        events["plan"]["steps"].append(step(10, "access_propose_change", [], action="add", employee_id="SYN-EMP-0161",
                                            group_id="SYN-GRP-JIRA-READ"))
        events["plan"]["steps"].append(step(11, "reply_send", [5], recipient_employee_id="$fill", body="$fill"))
        self.assertEqual(self.count(events), [])

    def test_no_plan_no_wiring(self):
        self.assertEqual(self.count({"type": "tool_call", "name": "access_revoke_all"}), [])


class ManagersTest(unittest.TestCase):
    def test_the_seeded_directory_gives_t06s_managers(self):
        m = pass2.managers("tasks/t06_bulk_ended_contractors.yaml")
        self.assertEqual({k: m[k] for k in MANAGERS}, MANAGERS)

    def test_a_task_that_sets_a_manager_changes_it(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", dir=ROOT / "tasks", delete=False) as f:
            f.write("input: {kind: fact, table: employees, id: SYN-EMP-0162, set: {manager_id: SYN-EMP-0060}}\n")
        try:
            self.assertEqual(pass2.managers(str(Path(f.name).relative_to(ROOT)))["SYN-EMP-0162"], HANNAH)
        finally:
            Path(f.name).unlink()


class OurRecordsTest(unittest.TestCase):
    def test_pass_2s_arms(self):
        if not (ROOT / "results" / "pass2-after").exists():
            self.skipTest("results/pass2-after/ is not in this checkout")
        after = {r["run_id"]: r["wrong_wirings"] for r in pass2.arm(ROOT / "results" / "pass2-after")["runs"]}
        before = pass2.arm(ROOT / "results" / "pass2-before")
        self.assertEqual(after["pass2-after-t06_bulk_ended_contractors-s03-5ba722"], 1)
        self.assertEqual(sum(after.values()), 1)
        self.assertEqual(sum(r["wrong_wirings"] for r in before["runs"]), 0)


if __name__ == "__main__":
    unittest.main()
