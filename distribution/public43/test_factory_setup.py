"""Exercise Factory consent and bounded retry without downloads or native execution."""
import unittest
from unittest.mock import Mock, patch

from factory import FactorySetup, retry_download


class FactorySetupTest(unittest.TestCase):
    def setUp(self):
        self.calls = Mock()
        self.wheels = self.calls.wheels
        self.tools = self.calls.tools
        self.wheels.valid = False
        self.wheel_rows = [
            {"file": f"wheel-{i}.whl", "url": f"https://example.invalid/{i}", "bytes": 1, "sha256": str(i) * 64}
            for i in range(1, 6)
        ]
        self.wheels.plan.return_value = {"plan": "wheel-ticket", "wheels": self.wheel_rows}
        self.godot = {
            "state": "missing", "plan": "godot-ticket", "url": "https://example.invalid/godot.zip",
            "bytes": 2, "sha256": "a" * 64,
        }
        self.tools.status.return_value = {
            "tools": {"godot": self.godot, "blender": {"plan": "not-in-scope"}},
            "opengl": {"state": "factory_missing"}, "ready": False,
        }
        self.tools.approve.return_value = "godot"
        self.setup = FactorySetup(self.wheels, self.tools, active=False)

    def approve(self, plan):
        return self.setup.install({"plan": plan["plan"], "consent": True})

    def test_one_approval_for_exact_missing_files(self):
        plan = self.setup.plan()
        self.assertEqual(plan["files"][:-1], self.wheel_rows)
        self.assertEqual(plan["files"][-1], {"file": "godot.zip", **{
            key: self.godot[key] for key in ("url", "bytes", "sha256")
        }})
        self.assertEqual(plan["bytes"], 7)
        self.wheels.install_approved.assert_not_called()
        self.tools.install_approved.assert_not_called()
        self.calls.reset_mock()
        self.assertEqual(self.approve(plan)["failed"], [])
        seen = [name for name, _, _ in self.calls.mock_calls]
        self.assertEqual(seen[:4], [
            "wheels.approve", "tools.approve", "wheels.install_approved", "tools.install_approved",
        ])
        self.tools.install_approved.assert_called_once_with("godot")
        with self.assertRaises(PermissionError):
            self.approve(plan)

    def test_cancellation_prevents_all_transfers(self):
        plan = self.setup.plan()
        self.setup.cancel({"plan": plan["plan"]})
        with self.assertRaises(PermissionError):
            self.approve(plan)
        self.wheels.approve.assert_not_called()
        self.tools.approve.assert_not_called()
        self.wheels.install_approved.assert_not_called()
        self.tools.install_approved.assert_not_called()

    def test_expired_or_false_consent_cannot_start_transfers(self):
        for approved in (False, True):
            with patch("factory.time.monotonic", return_value=10):
                plan = self.setup.plan()
            with patch("factory.time.monotonic", return_value=400), self.assertRaises(PermissionError):
                self.setup.install({"plan": plan["plan"], "consent": approved})
        self.wheels.install_approved.assert_not_called()
        self.tools.install_approved.assert_not_called()

    def test_transfer_failure_is_reported_and_does_not_block_other_approved_component(self):
        plan = self.setup.plan()
        self.wheels.install_approved.side_effect = OSError("cannot transfer")
        self.assertEqual(self.approve(plan)["failed"], ["wheels"])
        self.tools.install_approved.assert_called_once_with("godot")

    def test_mac_manual_godot_never_enters_batch(self):
        self.godot["plan"] = None
        plan = self.setup.plan()
        self.assertTrue(plan["godot_manual"])
        self.assertEqual(plan["files"], self.wheel_rows)
        self.approve(plan)
        self.tools.approve.assert_not_called()
        self.tools.install_approved.assert_not_called()

    def test_ready_tools_are_not_downloaded_again(self):
        self.wheels.valid = True
        self.godot.update(state="present", plan=None)
        self.tools.status.return_value.update(ready=True, opengl={"state": "present"})
        self.setup.active = True
        plan = self.setup.plan()
        self.assertEqual((plan["plan"], plan["files"], plan["ready"]), (None, [], True))
        self.wheels.plan.assert_not_called()
        self.wheels.install_approved.assert_not_called()
        self.tools.install_approved.assert_not_called()

    def test_one_retry_for_transient_transfer(self):
        row, target = {"file": "locked.whl"}, Mock()
        fetcher = Mock(side_effect=[TimeoutError(), None])
        retry_download(fetcher, row, target)
        self.assertEqual(fetcher.call_count, 2)
        self.assertTrue(all(call.args == (row, target) for call in fetcher.call_args_list))
        target.unlink.assert_called_once_with(missing_ok=True)

    def test_retry_is_bounded_and_rejected_hash_is_not_retried(self):
        for failure, count in ((TimeoutError(), 2), (ValueError("hash mismatch"), 1)):
            target, fetcher = Mock(), Mock(side_effect=failure)
            with self.assertRaises(type(failure)):
                retry_download(fetcher, {"file": "locked.whl"}, target)
            self.assertEqual(fetcher.call_count, count)


if __name__ == "__main__":
    unittest.main()
