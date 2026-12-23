import sys

from mobibot_desktop import app


def test_smoke_test_mode_constructs_and_closes_window_without_event_loop(monkeypatch):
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

        def close(self):
            self.closed = True

    application = None
    window = FakeWindow()

    def create_application(arguments):
        nonlocal application
        application = FakeApplication(arguments)
        return application

    monkeypatch.setattr(app, "QApplication", create_application)
    monkeypatch.setattr(app, "MainWindow", lambda: window)
    monkeypatch.setattr(sys, "argv", ["Mobibot", "--smoke-test"])

    assert app.main() == 0
    assert application is not None
    assert application.arguments == ["Mobibot"]
    assert window.shown is True
    assert window.closed is True
    assert application.processed == 2
