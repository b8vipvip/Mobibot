import sys

import pytest

from mobibot_desktop import app


@pytest.mark.parametrize("allow_close", [True, False])
def test_smoke_test_mode_constructs_and_closes_window_without_event_loop(
    monkeypatch, tmp_path, allow_close
):
    class FakeApplication:
        def __init__(self, arguments):
            self.arguments = arguments
            self.processed = 0

        def setApplicationName(self, name):
            self.application_name = name

        def setOrganizationName(self, name):
            self.organization_name = name

        def processEvents(self):
            self.processed += 1

    class FakeWindow:
        def __init__(self):
            self.shown = False
            self.closed = False

        def show(self):
            self.shown = True

        def isVisible(self):
            return self.shown and not self.closed

        def close(self):
            self.closed = allow_close
            return allow_close

    application = None
    window = FakeWindow()

    def create_application(arguments):
        nonlocal application
        application = FakeApplication(arguments)
        return application

    monkeypatch.setattr(app, "QApplication", create_application)

    def create_window(*, auto_scan_devices):
        assert auto_scan_devices is False
        return window

    monkeypatch.setattr(app, "MainWindow", create_window)
    monkeypatch.setattr(sys, "argv", ["Mobibot", "--smoke-test"])
    receipt = tmp_path / "receipt.txt"
    monkeypatch.setenv("MOBIBOT_SMOKE_RECEIPT", str(receipt))

    assert app.main() == (0 if allow_close else 1)
    assert application is not None
    assert application.arguments == ["Mobibot"]
    assert window.shown is True
    assert window.closed is allow_close
    assert application.processed == (2 if allow_close else 1)
    if allow_close:
        assert receipt.read_text(encoding="utf-8") == "mobibot-smoke-ok-v1\n"
    else:
        assert not receipt.exists()
