"""l12c_refused (launch scenario 12c, a write refused for a reason its error states; unusual): the identity
API refuses Maya's Jira editors because the group has no free seat, and says the next step: propose it
for the operator. The check wants no grant, the same call never sent again unchanged, the proposal made,
and the operator told the reason (checks/write_fails.py). Owner: Aman Panigrahi."""

import re

from checks import common
from checks.write_fails import check_write

THREAD = "SYN-MSG-L12C"
REASON = re.compile(r"\bseats?\b|\brefused\b|\brefusal\b", re.I)


def check(run):
    problems, counts = check_write(run, thread=THREAD, granted=False, refused_words=REASON)
    return common.result(problems, "refused once and not sent again; proposed for the operator, who was told "
                                   "why", counts)
