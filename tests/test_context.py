import json
import unittest
from unittest import mock

from tests.helpers import needs_safe_writes, FakeClient, HermioneTest, action, main, reply


def size(request):
    return sum(len(m["content"]) for m in request["messages"])


class ContextTest(HermioneTest):
    def agent_run(self, *replies, task="OBJECTIVE: audit the files"):
        client = FakeClient(*replies)
        with mock.patch.object(main, "client", client):
            main.run_agent(task, main.default_memory(), [])
        return client

    def check(self, client, task="OBJECTIVE: audit the files"):
        prompt = main.agent_prompt(main.default_memory())
        for request in client.requests:
            messages = request["messages"]
            self.assertLessEqual(size(request), main.CONTEXT_BUDGET)
            self.assertEqual(messages[0], {"role": "system", "content": prompt})
            self.assertEqual(messages[1], {"role": "user", "content": task})

    def test_large_reads_stay_within_budget_and_steps_continue(self):
        for i in range(30):
            (self.workspace / f"f{i}").write_text(f"file{i} " + "y" * 25_000)
        self.answer = "y"  # creating a folder after reading files asks first
        steps = [reply([action("READ_FILE", f"f{s * 5 + i}") for i in range(5)]) for s in range(5)]
        client = self.agent_run(*steps, reply([action("CREATE_DIR", "report")], done=True))
        self.check(client)
        self.assertEqual(len(client.requests), 6)
        self.assertTrue((self.workspace / "report").is_dir())
        last = client.requests[-1]["messages"]
        self.assertIn("file20 ", last[-1]["content"])  # newest results are present
        text = json.dumps(last)
        self.assertIn("earlier step(s)", text)
        self.assertIn("READ_FILE f0 (ok)", text)

    @needs_safe_writes
    def test_large_writes_are_not_resent(self):
        self.answer = "y"
        steps = [reply([action("WRITE_FILE", f"w{s}{i}", "Z" * 99_000) for i in range(5)])
                 for s in range(5)]
        client = self.agent_run(*steps, reply(done=True))
        self.check(client)
        self.assertNotIn("Z" * 300, json.dumps(client.requests))
        self.assertEqual((self.workspace / "w00").stat().st_size, 99_000)

    def test_hostile_escaping_still_fits(self):
        for i in range(5):
            (self.workspace / f"c{i}").write_text('\x01"\\' * 8000)
        client = self.agent_run(reply([action("READ_FILE", f"c{i}") for i in range(5)]), reply(done=True))
        self.check(client)

    def test_minimum_budget(self):
        (self.workspace / "f").write_text("q" * 30_000)
        with mock.patch.object(main, "CONTEXT_BUDGET", 10_000):
            client = self.agent_run(*[reply([action("READ_FILE", "f")])] * 4, reply(done=True))
            self.check(client)

    def test_repeated_reads_are_sent_once(self):
        (self.workspace / "f").write_text("UNIQUE-CONTENT")
        read = reply([action("READ_FILE", "f")])
        client = self.agent_run(read, read, read, reply(done=True))
        self.assertEqual(json.dumps(client.requests[-1]).count("UNIQUE-CONTENT"), 1)

    def test_long_history(self):
        history = []
        for i in range(40):
            history.append({"role": "user", "content": f"q{i} " + "a" * 5_000})
            history.append({"role": "assistant", "content": reply(speech="b" * 5_000)})
        system, messages = main.build_context("SYSTEM", history, "CURRENT", [])
        self.assertTrue(system.startswith("SYSTEM"))
        self.assertIn(main.OMITTED, system)
        self.assertEqual(messages[-1], {"role": "user", "content": "CURRENT"})
        self.assertEqual(messages[0]["role"], "user")
        self.assertIn("q39 ", messages[-3]["content"])
        self.assertLessEqual(len(system) + sum(len(m["content"]) for m in messages), main.CONTEXT_BUDGET)
        for message in messages:
            if message["role"] == "assistant":
                json.loads(message["content"])

    def test_chat_with_long_history_and_large_memory_notes(self):
        memory = main.default_memory()
        memory["notes"] = ["n" * 30_000]
        client, history = FakeClient(reply()), []
        with mock.patch.object(main, "client", client):
            main.chat_turn("hi", memory, history)
        self.assertEqual((client.requests, history), ([], []))
        self.assertIn("context budget", self.output.getvalue())

    def test_oversized_objective_is_refused_not_cut(self):
        client = self.agent_run(reply(), task="x" * 30_000)
        self.assertEqual(client.requests, [])
        self.assertIn("context budget", self.output.getvalue())

    def test_placeholder_is_never_written_to_a_file(self):
        self.answer = "y"
        (self.workspace / "f").write_text("m" * 30_000)
        shortened = main.clip("m" * 30_000, 500)
        ok, message = main.execute_actions([action("WRITE_FILE", "f", shortened)])[0]
        self.assertFalse(ok)
        self.assertEqual((self.workspace / "f").stat().st_size, 30_000)
        self.assertEqual(self.prompts, [])

    def test_budget_setting(self):
        for value, expected in (("50000", 50_000), ("5", 10_000), ("junk", 20_000), ("", 20_000)):
            with mock.patch.dict(main.os.environ, {"HERMIONE_CONTEXT_CHARS": value}):
                self.assertEqual(main.load_context_budget(), expected)



class HistoryRoomTest(unittest.TestCase):
    def test_history_is_whole_when_there_is_room(self):
        question, answer = "a" * 8_000, "b" * 7_000
        history = [{"role": "user", "content": question}, {"role": "assistant", "content": reply(speech=answer)}]
        _, messages = main.build_context("S", history, "now", [])
        self.assertEqual(messages[0]["content"], question)
        self.assertEqual(json.loads(messages[1]["content"])["speech"], answer)

    def test_only_generated_placeholders_block_a_write(self):
        self.assertIsNone(main.PLACEHOLDER_RE.search('OMITTED = "[[OMITTED"'))
        self.assertTrue(main.PLACEHOLDER_RE.search(main.clip("x" * 999, 100)))


if __name__ == "__main__":
    unittest.main()
