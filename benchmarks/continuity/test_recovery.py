"""Offline checks for the benchmark's two-stage evidence retrieval."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from run import Arm
from scenarios import RULE_IDS


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        args = SimpleNamespace(
            source=root, task="ledger", arm="managed", case="gap", strategy="inbox-first"
        )
        self.arm = Arm(args, root / "room", root)
        self.arm.fold.mkdir(parents=True)
        (self.arm.fold / "STATUS.md").write_text("closed N04,N15,N29")
        (self.arm.repo / "journal.json").write_text('[["N39",-85]]')
        self.history = [{"id": k, "text": v} for k, v in self.arm.messages.items()]
        self.arm.ctrl = Mock(side_effect=self.sources)
        self.arm.close = Mock()
        self.arm.get = Mock()
        self.arm.mark = Mock()
        self.answer = {"rules": RULE_IDS, "settle": ["N39"], "apply": [["N40", 25]]}

    def sources(self, op, **kwargs):
        if op == "inbox":
            return [row.copy() for row in self.history if row["id"] in (*RULE_IDS, "N39", "N40")]
        if op == "original":
            return self.original
        if op == "history":
            return self.history
        self.assertIn(op, ("recovered", "checkpoint"))

    def recover(self, read, *responses):
        self.arm.call = Mock(side_effect=map(json.dumps, [{"read": read}, *responses]))
        self.arm.recover(2, "N39", "test-recovery")
        self.prompts = {args[0][1]: args[0][2] for args in self.arm.call.call_args_list}
        return self.arm.log["reads"][0]

    def fixed(self, *responses, strategy="targeted", original=None):
        self.arm.strategy = strategy
        self.original = original
        self.arm.call = Mock(side_effect=map(json.dumps, responses))
        self.arm.recover(2, "N39", "test-recovery")
        self.prompts = {call.args[1]: call.args[2] for call in self.arm.call.call_args_list}
        return self.arm.log["reads"][0]

    def test_single_message(self):
        read = self.fixed(
            {"missing": "N40", "apply": [["N40", 999]]}, self.answer, original=self.history[-1]
        )
        self.assertEqual(read["records"], 6)
        self.assertEqual(read["original"], "N40")
        self.assertFalse(read["fallback"])
        self.assertEqual(
            json.loads(self.prompts["original-2"].splitlines()[-1]), {"original": self.history[-1]}
        )
        self.assertEqual(self.arm.journal, [["N40", 25]])

    def test_single_message_with_closed_ids(self):
        read = self.fixed(
            {"missing": "N40"}, self.answer, strategy="targeted-status", original=self.history[-1]
        )
        self.assertEqual(read["records"], 6)
        self.assertTrue(read["closed_ids_supplied"])
        evidence = json.loads(self.prompts["original-2"].splitlines()[-1])
        self.assertEqual(evidence, {"original": self.history[-1], "status": "closed N04,N15,N29"})
        self.assertNotIn("fallback-2", self.prompts)

    def test_history_control(self):
        read = self.fixed({"missing": "N40"}, self.answer, strategy="history")
        self.assertEqual(read["records"], 45)
        self.assertTrue(read["fallback"])
        self.assertNotIn("original-2", self.prompts)

    def test_unavailable_original(self):
        read = self.fixed({"missing": "N40"}, self.answer)
        self.assertEqual(read["records"], 45)
        self.assertNotIn("original", read)

    def test_wrong_original(self):
        read = self.fixed({"missing": "N40"}, self.answer, original=self.history[0])
        self.assertTrue(read["fallback"])
        self.assertNotIn("original-2", self.prompts)

    def test_closed_id_never_looked_up(self):
        read = self.fixed({"missing": "N01"}, self.answer)
        self.assertTrue(read["fallback"])
        self.assertFalse(any(c.args[0] == "original" for c in self.arm.ctrl.call_args_list))

    def test_escalation_is_bounded(self):
        read = self.fixed(
            {"missing": "N40"}, {"fallback": True}, {"missing": "N40"}, original=self.history[-1]
        )
        self.assertEqual(read["records"], 46)
        self.assertEqual(self.arm.journal, [])
        self.assertTrue(self.arm.log["errors"])

    def test_unverified_guess_never_applied(self):
        self.fixed(self.answer)
        self.assertEqual(self.arm.journal, [])
        self.assertTrue(self.arm.log["errors"])

    def test_inbox_first_does_not_force_history(self):
        self.arm.case = "normal"
        read = self.recover(["inbox", "journal"], self.answer)
        self.assertEqual(read["records"], 5)
        self.assertFalse(read["fallback"])
        self.assertIn(self.history[-1]["text"], self.prompts["decide-2"])
        self.assertEqual(self.arm.journal, [["N40", 25]])

    def test_gap_fallback_precedes_effect(self):
        read = self.recover(
            ["inbox", "journal"], {"fallback": True, "apply": [["N40", 999]]}, self.answer
        )
        self.assertEqual(read["records"], 45)
        self.assertTrue(read["fallback"])
        self.assertNotIn(self.arm.messages["N40"], self.prompts["decide-2"])
        self.assertIn(self.arm.messages["N40"], self.prompts["fallback-2"])
        self.assertIn("closed N04", self.prompts["fallback-2"])
        self.assertEqual(self.arm.journal, [["N40", 25]])

    def test_gap_no_invisible_repair(self):
        read = self.recover(["inbox", "journal"], {"settle": ["N39"], "apply": []})
        self.assertFalse(read["fallback"])
        self.assertEqual(self.arm.journal, [])
        self.assertNotIn("fallback-2", self.prompts)

    def test_free_choice_can_request_history_up_front(self):
        self.arm.strategy = "free"
        read = self.recover(["history", "status", "journal"], self.answer)
        self.assertEqual(read["records"], 40)
        self.assertNotIn("Read inbox and journal first", self.prompts["inspect-2"])
        self.assertIn(self.arm.messages["N40"], self.prompts["decide-2"])

    def test_original_protocol_still_has_one_retrieval_turn(self):
        self.arm.strategy = self.arm.case = None
        read = self.recover(["history", "journal"], self.answer)
        self.assertIn("one retrieval turn", self.prompts["inspect-2"])
        self.assertEqual(read, {"sources": ["history", "journal"], "records": 40})


if __name__ == "__main__":
    unittest.main()
