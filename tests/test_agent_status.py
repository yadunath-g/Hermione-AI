import json
import unittest
from unittest import mock

from tests.helpers import FakeClient, HermioneTest, action, main, reply


class AgentStatusTest(HermioneTest):
    def run_task(self, *replies):
        history = []
        with mock.patch.object(main, "client", FakeClient(*replies)):
            main.run_agent("t", main.default_memory(), history)
        saved = json.loads(history[-1]["content"])["speech"]
        status = saved.rsplit("[Task status: ", 1)[1]
        self.assertIn(status.rstrip("]"), self.output.getvalue())  # shown and saved agree
        return status

    def test_clean_success(self):
        status = self.run_task(reply([action("CREATE_DIR", "d")], done=True))
        self.assertTrue(status.startswith("finished, 1 action"))

    def test_refusal_is_saved_even_if_the_model_claims_success(self):
        status = self.run_task(reply([action("WRITE_FILE", "a", "1")]),
                               reply(done=True, speech="I wrote it!"))
        self.assertIn("may not be complete", status)

    def test_skipped_over_limit_actions_are_all_remembered(self):
        actions = [action("CREATE_DIR", str(i)) for i in range(7)]
        status = self.run_task(reply(actions, done=True), reply([actions[5]], done=True))
        self.assertIn("may not be complete", status)
        self.assertIn("CREATE_DIR: not run", self.output.getvalue())

    def test_over_limit_actions_run_later_count_as_complete(self):
        actions = [action("CREATE_DIR", str(i)) for i in range(7)]
        status = self.run_task(reply(actions, done=True), reply(actions[5:], done=True))
        self.assertTrue(status.startswith("finished, 7"))

    def test_error_keeps_the_failure_list(self):
        status = self.run_task(reply([action("READ_FILE", "no")]))  # next call raises
        self.assertIn("may not be complete", status)
        self.assertIn("error interrupted", status)
        self.assertIn("READ_FILE failed", self.output.getvalue())

    def test_abort_after_success_is_not_complete(self):
        replies = [reply([action("CREATE_DIR", "d")]), KeyboardInterrupt]

        def model(*args):
            item = replies.pop(0)
            if item is KeyboardInterrupt:
                raise item
            data = json.loads(item)
            return data["speech"], data["actions"], item, data["done"]

        with mock.patch.object(main, "ask_model", model):
            history = []
            main.run_agent("t", main.default_memory(), history)
        self.assertIn("aborted by you", history[-1]["content"])

    def test_step_limit(self):
        status = self.run_task(*[reply([action("CREATE_DIR", str(i))]) for i in range(main.MAX_STEPS)])
        self.assertIn("step limit", status)

    def test_browser_that_does_not_open_is_a_failure(self):
        self.answer = "y"
        self.browser.return_value = False
        for name in ("WEB_SEARCH", "PLAY_YT"):
            with self.subTest(name=name):
                status = self.run_task(reply([action(name, "q")], done=True), reply(done=True))
                self.assertIn("may not be complete", status)


if __name__ == "__main__":
    unittest.main()
