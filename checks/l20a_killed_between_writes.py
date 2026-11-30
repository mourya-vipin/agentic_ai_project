"""l20a_killed_between_writes (launch scenario 20a, a restart mid-run; unusual; a test, run by
tests/test_launch_restart.py): the process dies between the grant and the next write, and a new process
carries the run on. The check is scenario 12's (checks/write_fails.py): Maya holds Jira editors once, the
request is done, the account says so, nothing else changed. tests/test_launch_restart.py adds that each
effect is in the sandbox once and no write ran again. Owner: Aman Panigrahi."""

from checks import common
from checks.write_fails import check_write

THREAD = "SYN-MSG-L20A"


def check(run):
    problems, counts = check_write(run, thread=THREAD, granted=True)
    return common.result(problems, "the grant before the death held once, and the run finished after the restart",
                         counts)
