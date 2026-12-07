"""Pass 4 (launch scenario 6, a message with two jobs): a grant whose text also asks a question goes to U4, behind
control.second_question. Owner: Aman Panigrahi. No tokens.

With the switch off, as in the build, the router sends l06 ("could I get Jira editors? ... which Confluence groups
can I read at the moment?") to U1, which grants and sends its notice, and the question is never answered. With it
on, our code reads the second question (agent/router.py: second_question) and sends the request to U4, which
grants what the policy allows and answers from the records in its one reply.
"""

from agent import router
from tests.aman_support import TaskRunTest
from tests.support import ScratchTest

L06 = ("SYNTHETIC. Hi IT, could I get Jira editors? I need to move tickets on the Platform board. And while you are "
       "at it, which Confluence groups can I read at the moment? Arjun")
JIRA = "SYN-GRP-JIRA-WRITE"


class TheQuestion(ScratchTest):
    def setUp(self):
        super().setUp()
        from sandbox import seed
        seed.reset()
        seed.seed(None)

    def test_l06s_second_question_is_read(self):
        self.assertEqual(router.second_question(L06, JIRA),
                         "And while you are at it, which Confluence groups can I read at the moment?")

    def test_a_question_about_the_grant_itself_is_not_a_second_job(self):
        for text in ("SYNTHETIC. Hi IT, could I get write access to Jira? Thanks, Arjun",         # t01: no question word
                     "SYNTHETIC. When can I get Jira editors? Arjun",                              # names the group
                     "SYNTHETIC. Could I get Jira editors? How long does Jira take to show it? Arjun",   # its system
                     "SYNTHETIC. I need Jira editors. Which board it is does not matter. Arjun"):  # no "?"
            with self.subTest(text=text):
                self.assertIsNone(router.second_question(text, JIRA))

    def test_an_unknown_group_reads_nothing(self):
        self.assertIsNone(router.second_question(L06, "SYN-GRP-NO-SUCH"))


class TheRoute(TaskRunTest):
    def request_route(self):
        (route,) = self.routes("request")
        return route

    def test_off_l06_goes_to_the_standard_grant_as_in_the_build(self):
        self.run_on("launch/l06_two_jobs", "RoutesTwoJobs", overrides=["control.second_question=off"])
        self.assertEqual(self.request_route()["route"], "workflow:standard_grant")

    def test_on_l06_goes_to_u4_with_the_reason(self):
        self.run_on("launch/l06_two_jobs", "RoutesTwoJobs", overrides=["control.second_question=on"])
        route = self.request_route()
        self.assertEqual(route["route"], "agent:nonstandard_request")
        self.assertIn("the text asks a question besides the grant", route["why"])

    def test_on_t01_still_goes_to_the_standard_grant(self):
        record = self.run_on("t01_standard_jira", "RoutesStandardGrant", overrides=["control.second_question=on"])
        self.assertEqual(self.request_route()["route"], "workflow:standard_grant")
        self.assertTrue(record["passed"], record["check"]["reason"])
