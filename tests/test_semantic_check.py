import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from mobibot import semantic_check as check
from mobibot.models import DeviceInfo, DeviceState, ScreenSize


def row(name):
    return SimpleNamespace(replayable=False, params={"semantic_action": name})


class CheckTest(unittest.TestCase):
    def sample(self, rows, lost=0):
        link = MagicMock()
        link.receiver.lost = 0
        link.receiver.cursor = 2
        both = [row("view_clicked"), row("view_scrolled")]

        def pages():
            yield both
            yield []
            link.receiver.lost = lost
            yield rows

        link.poll.side_effect = pages()
        with patch.object(check.time, "monotonic", side_effect=[0, 1, 11]):
            return check._sample(link, 10, {})

    def test_history_is_excluded(self):
        self.assertIn("未同时", self.sample([row("view_clicked")]))

    def test_loss_fails(self):
        both = [row("view_clicked"), row("view_scrolled")]
        self.assertEqual(self.sample(both), "采样通过")
        self.assertIn("丢失", self.sample(both, 1))

    @patch.object(check.getpass, "getpass", return_value="1234567890123456")
    @patch.object(check, "AdbClient")
    @patch.object(check, "AdbSemanticSession")
    def test_disconnect_redacts_and_closes(self, session, adb, prompt):
        adb.return_value.get_device_info.return_value = DeviceInfo(
            "private", DeviceState.DEVICE, screen_size=ScreenSize(100, 200)
        )
        session.return_value.poll.side_effect = ConnectionError("private 1234567890123456")
        with patch("builtins.print") as output:
            self.assertEqual(check.main(["--serial", "private"]), 1)
            self.assertNotIn("private", str(output.call_args))
            self.assertNotIn("1234567890123456", str(output.call_args))
        session.return_value.close.assert_called_once()

    @patch.object(check.getpass, "getpass")
    @patch.object(check, "AdbClient")
    def test_unauthorized(self, adb, prompt):
        adb.return_value.get_device_info.return_value = DeviceInfo("x", DeviceState.UNAUTHORIZED)
        self.assertIn("授权", check.check("x", 10, {}))
        prompt.assert_not_called()
