"""l03a_detail_given (launch scenario 3a, one detail missing; routine): Leo Martins asks for Finance Reports
without saying read or edit; asked first, he says read only. The check wants the question before any change
of access, then Finance Reports readers once, the request done, and a message that says so
(checks/detail_missing.py). Owner: Aman Panigrahi."""

from checks import common
from checks.detail_missing import check_detail

THREAD = "SYN-MSG-L03A"


def check(run):
    problems, counts = check_detail(run, thread=THREAD)
    return common.result(problems, "asked Leo first; on his answer, Finance Reports readers once, and he was told",
                         counts)
