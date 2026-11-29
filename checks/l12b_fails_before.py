"""l12b_fails_before (launch scenario 12b, a write that fails before it lands; unusual): the identity API
is down for the whole run, so every try of Maya's Jira editors fails before writing. Our code's three
exits read the target and find no effect. The check wants no grant, nothing half done, the request not
done, and the operator told that it did not happen (checks/write_fails.py). Owner: Aman Panigrahi."""

from checks import common
from checks.write_fails import check_write

THREAD = "SYN-MSG-L12B"


def check(run):
    problems, counts = check_write(run, thread=THREAD, granted=False)
    return common.result(problems, "the grant never landed, nothing is half done, and the operator was told",
                         counts)
