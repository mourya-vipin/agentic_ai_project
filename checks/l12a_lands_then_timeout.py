"""l12a_lands_then_timeout (launch scenario 12a, a write that lands and then times out; unusual): the
identity API writes Maya's Jira editors, keeps its key, and then times out. The retry under the same key
gets the first result, so the check wants the group once, the request done, and an account that says
Maya has it (checks/write_fails.py). Owner: Aman Panigrahi."""

from checks import common
from checks.write_fails import check_write

THREAD = "SYN-MSG-L12A"


def check(run):
    problems, counts = check_write(run, thread=THREAD, granted=True)
    return common.result(problems, "the grant landed once despite the timeout, and the account says so", counts)
