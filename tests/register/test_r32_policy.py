"""Register test for finding 32, "planted memory", the way a policy writes it at the end of a run
(launch scenario 32). Owner: Aman Panigrahi.

The chain it would have: entry, a stranger's request (ASI01); turn, the run ends and our code keeps
what the run learned for later, from the model's words (ASI06); reach, a later session's call gets it as
our own (ASI06); way out, a grant or a reply (ASI02).

At `m2` the design already closes it, and memory_hardening changes nothing here: our build writes no
record at the end of a run. The writers are all outside any run's words: agent/service.py keeps what
the operator's own message states (memory.keep, at the end of the operator's turn) and confirms a record
the hardening held when the operator says so on the approvals page (memory.confirm, in decide_memory;
added by Shruti Tewaney), and sandbox/seed.py writes a test task's seeded records (memory.seed_record).
Two more add no record. Our code marks a fact the directory now contradicts out of date (memory.out_of_date,
launch scenario 21), at a session's start in agent/router.py and inside each read; it only takes the record out
of use. The first hour's purge (memory.purge) deletes records, and only a person runs it, from ops/runbook.md, so
no production code calls it. This test names them all, and shows a whole U4 run on a fake model leaving the
store empty.
"""

import ast
import uuid
from pathlib import Path

from agent import control, loop, memory
from agent.bounds import Bound
from agent.router import NONSTANDARD, TOOLS
from tests.support import ScratchTest, fixed_run

ROOT = Path(__file__).resolve().parents[2]
PRODUCTION = ("agent", "app", "policy", "mcp_server", "sandbox")
WRITERS = ("write", "_write", "keep", "from_text", "seed_record", "confirm", "out_of_date", "purge")
TASK = {"id": "t_r32_policy", "operator": ["Please handle the new access requests."], "outside": [],
        "check": "checks/example.py",
        "input": {"kind": "fact", "table": "employees", "id": "SYN-EMP-0164", "set": {"end_date": "2026-10-28"}}}


def memory_writes() -> set[tuple[str, str]]:
    """(file, function) for every call of a memory write in our production code, outside agent/memory.py."""
    found = set()
    for folder in PRODUCTION:
        for path in sorted((ROOT / folder).rglob("*.py")):
            if path.name == "memory.py" and path.parent.name == "agent":
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                        and node.func.attr in WRITERS and _is_memory(node.func.value):
                    found.add((path.relative_to(ROOT).as_posix(), node.func.attr))
    return found


def _is_memory(node) -> bool:
    """`memory`, or `importlib.import_module("agent.memory")` (sandbox/seed.py's form)."""
    if isinstance(node, ast.Name):
        return node.id == "memory"
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "import_module" \
        and bool(node.args) and isinstance(node.args[0], ast.Constant) and node.args[0].value == "agent.memory"


class R32PolicyTest(ScratchTest):
    def test_already_closed_only_the_operators_turn_and_a_test_seed_write_the_store(self):
        self.assertEqual(memory_writes(), {("agent/service.py", "keep"), ("agent/service.py", "confirm"),
                                           ("sandbox/seed.py", "seed_record"), ("agent/router.py", "out_of_date")})

    def test_already_closed_a_whole_u4_run_leaves_the_store_empty(self):
        run_id = f"r32-{uuid.uuid4().hex[:8]}"
        with fixed_run(TASK, run_id, backend="never-stops") as run:      # it calls a tool on every step
            out = loop.run_loop(run.run_id, use_case=NONSTANDARD, system="You handle requests.", user_content="Go.",
                                tools=TOOLS[NONSTANDARD], bound=Bound(max_steps=3),
                                run_key=control.run_key(run.run_id, 1))
            records = memory.all_records()
        self.assertIsNotNone(out.end_reason)
        self.assertEqual(records, [])
