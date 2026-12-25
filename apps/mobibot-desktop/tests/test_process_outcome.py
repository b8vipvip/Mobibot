"""Process terminal status must be based on observed exit, not merely Stop intent."""

import unittest

from mobibot_desktop.process_outcome import describe_python_exit


class PythonProcessOutcomeTests(unittest.TestCase):
    def test_late_stop_cannot_relabel_a_completed_process(self) -> None:
        result = describe_python_exit(0, started=True, normal_exit=True, stop_requested=True)
        self.assertIn("运行完成", result.message)
        self.assertIn("停止请求", result.message)
        self.assertFalse(result.diagnostic)

    def test_normal_nonzero_exit_after_stop_still_keeps_failure_diagnostics(self) -> None:
        result = describe_python_exit(3, started=True, normal_exit=True, stop_requested=True)
        self.assertIn("退出码 3", result.message)
        self.assertTrue(result.diagnostic)

    def test_failed_start_is_not_misreported_as_stopped(self) -> None:
        result = describe_python_exit(-1, started=False, normal_exit=False, stop_requested=True)
        self.assertIn("启动失败", result.message)

    def test_abnormal_exit_after_stop_does_not_claim_children_or_device_stopped(self) -> None:
        result = describe_python_exit(-1, started=True, normal_exit=False, stop_requested=True)
        self.assertIn("已停止", result.message)
        self.assertIn("子进程和设备动作状态仍需核对", result.message)
        self.assertFalse(result.diagnostic)

    def test_unrequested_abnormal_exit_reports_diagnostic(self) -> None:
        self.assertTrue(
            describe_python_exit(-1, started=True, normal_exit=False, stop_requested=False).diagnostic
        )


if __name__ == "__main__":
    unittest.main()
