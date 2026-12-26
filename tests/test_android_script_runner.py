# ruff: noqa: I001
from __future__ import annotations

import json
import runpy
import threading
from pathlib import Path

import pytest


ENTRYPOINT = (
    Path(__file__).resolve().parents[1]
    / "apps"
    / "mobibot-android"
    / "app"
    / "src"
    / "main"
    / "python"
    / "mobibot_android_entry.py"
)
ANDROID_ENTRY = runpy.run_path(str(ENTRYPOINT))


class FakeBridge:
    def __init__(self) -> None:
        self.actions: list[tuple[object, ...]] = []

    def ensure_ready(self, serial: str) -> None:
        assert serial == "android-local"

    def screen_size(self, serial: str) -> tuple[int, int]:
        assert serial == "android-local"
        return (1080, 2400)

    def tap(self, serial: str, x: int, y: int) -> None:
        self.actions.append(("tap", serial, x, y))

    def swipe(
        self, serial: str, x1: int, y1: int, x2: int, y2: int, duration_ms: int
    ) -> None:
        self.actions.append(("swipe", serial, x1, y1, x2, y2, duration_ms))

    def press(self, serial: str, keycode: str) -> None:
        self.actions.append(("press", serial, keycode))

    def text(self, serial: str, value: str) -> None:
        self.actions.append(("text", serial, value))


class FakeCancellation:
    def __init__(self, cancel_after_progress: int | None = None) -> None:
        self.progress_count = 0
        self.cancel_after_progress = cancel_after_progress

    def isCancelled(self) -> bool:
        return (
            self.cancel_after_progress is not None
            and self.progress_count >= self.cancel_after_progress
        )


class FakeProgress:
    def __init__(self, cancellation: FakeCancellation) -> None:
        self.events: list[dict[str, object]] = []
        self.cancellation = cancellation

    def onProgress(self, payload: str) -> None:
        event = json.loads(payload)
        self.events.append(event)
        self.cancellation.progress_count += 1


def test_run_script_executes_native_phone_actions_and_reports_progress():
    bridge = FakeBridge()
    cancellation = FakeCancellation()
    progress = FakeProgress(cancellation)
    source = json.dumps(
        {
            "version": 1,
            "name": "登录流程",
            "steps": [
                {"action": "tap", "params": {"x": 120, "y": 300}},
                {"action": "long_press", "params": {"x": 200, "y": 400, "duration": 1.2}},
                {
                    "action": "swipe",
                    "params": {
                        "x1": 10, "y1": 20, "x2": 30, "y2": 40, "duration": 0.4
                    },
                },
                {"action": "wait", "params": {"seconds": 0}},
                {"action": "text", "params": {"value": "你好"}},
                {"action": "press", "params": {"keycode": "BACK"}},
            ],
        },
        ensure_ascii=False,
    )

    result = json.loads(
        ANDROID_ENTRY["run_script"](bridge, source, cancellation, progress)
    )

    assert result == {
        "status": "completed",
        "name": "登录流程",
        "steps": 6,
        "executed_steps": 6,
        "results": 6,
    }
    assert bridge.actions == [
        ("tap", "android-local", 120, 300),
        ("swipe", "android-local", 200, 400, 200, 400, 1200),
        ("swipe", "android-local", 10, 20, 30, 40, 400),
        ("text", "android-local", "你好"),
        ("press", "android-local", "BACK"),
    ]
    step_events = [event for event in progress.events if event["type"] == "step"]
    result_events = [event for event in progress.events if event["type"] == "step_result"]
    assert [event["index"] for event in step_events] == [1, 2, 3, 4, 5, 6]
    assert [event["index"] for event in result_events] == [1, 2, 3, 4, 5, 6]
    assert progress.events[0]["total"] == 6
    assert [event["replay_policy"] for event in result_events] == [
        "confirm", "confirm", "confirm", "safe", "confirm", "confirm"
    ]


@pytest.mark.parametrize("cancel_after_progress, expected_count", [(1, 0), (2, 1)])
def test_run_script_cancels_at_safe_step_boundary(cancel_after_progress, expected_count):
    bridge = FakeBridge()
    cancellation = FakeCancellation(cancel_after_progress=cancel_after_progress)
    progress = FakeProgress(cancellation)
    source = json.dumps(
        {
            "version": 1,
            "name": "可取消脚本",
            "steps": [
                {"action": "tap", "params": {"x": 10, "y": 20}},
                {"action": "tap", "params": {"x": 30, "y": 40}},
            ],
        }
    )

    result = json.loads(
        ANDROID_ENTRY["run_script"](bridge, source, cancellation, progress)
    )

    assert result == {
        "status": "cancelled",
        "name": "可取消脚本",
        "executed_steps": expected_count,
    }
    assert bridge.actions == ([("tap", "android-local", 10, 20)] if expected_count else [])
    assert len([event for event in progress.events if event["type"] == "step_result"]) == (
        expected_count
    )


def test_cancelled_double_tap_reports_partial_effect_without_counting_completed_step():
    bridge = FakeBridge()

    class CancelAfterFirstTap(FakeCancellation):
        def isCancelled(self) -> bool:
            return bool(bridge.actions)

    cancellation = CancelAfterFirstTap()
    progress = FakeProgress(cancellation)
    source = json.dumps({
        "version": 1, "name": "双击取消",
        "steps": [
            {"action": "double_tap", "params": {"x": 10, "y": 20, "interval": 0.1}},
            {"action": "tap", "params": {"x": 30, "y": 40}},
        ],
    })
    result = json.loads(ANDROID_ENTRY["run_script"](bridge, source, cancellation, progress))
    assert result == {
        "status": "cancelled", "name": "双击取消", "executed_steps": 0,
        "partial_effect_possible": True,
    }
    assert bridge.actions == [("tap", "android-local", 10, 20)]
    assert not any(event["type"] == "step_result" for event in progress.events)


@pytest.mark.parametrize("source", ["", "not-json", "[]"])
def test_run_script_rejects_invalid_script_document(source):
    with pytest.raises(ValueError):
        ANDROID_ENTRY["run_script"](
            FakeBridge(), source, FakeCancellation(), FakeProgress(FakeCancellation())
        )


def test_run_script_rejects_invalid_action_before_device_input():
    bridge = FakeBridge()
    source = json.dumps(
        {
            "version": 1,
            "name": "非法脚本",
            "steps": [{"action": "tap", "params": {"x": -1, "y": 20}}],
        }
    )
    with pytest.raises(ValueError, match="非负整数"):
        ANDROID_ENTRY["run_script"](
            bridge, source, FakeCancellation(), FakeProgress(FakeCancellation())
        )
    assert bridge.actions == []

def test_recording_session_survives_separate_android_entrypoint_calls():
    bridge = FakeBridge()
    first_phone = ANDROID_ENTRY["create_phone"](bridge)
    second_phone = ANDROID_ENTRY["create_phone"](bridge)
    assert first_phone is second_phone

    session_id = ANDROID_ENTRY["start_recording"](bridge)
    cancellation = FakeCancellation()
    progress = FakeProgress(cancellation)
    source = json.dumps(
        {
            "version":  1,
            "name": "录制中的脚本",
            "steps": [
                {"action": "tap", "params": {"x": 80, "y": 160}},
                {"action": "text", "params": {"value": "跨入口录制"}},
            ],
        },
        ensure_ascii=False,
    )
    result = json.loads(
        ANDROID_ENTRY["run_script"](bridge, source, cancellation, progress)
    )
    generated = json.loads(ANDROID_ENTRY["stop_recording"](bridge, "持久录制"))

    assert session_id
    assert result["status"] == "completed"
    assert [step["action"] for step in generated["steps"] if step["action"] != "wait"] == [
        "tap", "text"
    ]
    assert generated["name"] == "持久录制"


def test_recording_pause_and_resume_entrypoints_share_phone_instance():
    bridge = FakeBridge()
    ANDROID_ENTRY["start_recording"](bridge)
    ANDROID_ENTRY["pause_recording"](bridge)
    assert json.loads(ANDROID_ENTRY["resume_recording"](bridge))["status"] == "recording"
    source = json.dumps(
        {
            "version": 1,
            "name": "恢复录制",
            "steps": [{"action": "press", "params": {"keycode": "BACK"}}],
        }
    )
    ANDROID_ENTRY["run_script"](
        bridge, source, FakeCancellation(), FakeProgress(FakeCancellation())
    )
    generated = json.loads(ANDROID_ENTRY["stop_recording"](bridge, "恢复录制"))
    assert [step["action"] for step in generated["steps"] if step["action"] != "wait"] == [
        "press"
    ]



def test_run_script_supports_live_breakpoints_and_resume():
    bridge = FakeBridge()
    cancellation = FakeCancellation()

    class BreakpointProgress(FakeProgress):
        def onProgress(self, payload: str) -> None:
            super().onProgress(payload)
            event = json.loads(payload)
            if event.get("type") == "step" and event.get("index") == 1:
                updated = json.loads(ANDROID_ENTRY["control_script"]("toggle_breakpoint", 1))
                assert updated["enabled"] is True
                timer = threading.Timer(
                    0.05,
                    lambda: ANDROID_ENTRY["control_script"]("resume"),
                )
                timer.start()

    progress = BreakpointProgress(cancellation)
    source = json.dumps(
        {
            "version": 1,
            "name": "断点调试",
            "steps": [
                {"action": "tap", "params": {"x": 10, "y": 20}},
                {"action": "tap", "params": {"x": 30, "y": 40}},
            ],
        }
    )

    result = json.loads(
        ANDROID_ENTRY["run_script"](bridge, source, cancellation, progress)
    )

    assert result["status"] == "completed"
    assert [event["type"] for event in progress.events] == [
        "step", "step_result", "breakpoint", "step", "step_result"
    ]
    assert bridge.actions == [
        ("tap", "android-local", 10, 20),
        ("tap", "android-local", 30, 40),
    ]


def test_script_control_rejects_when_no_script_is_running():
    with pytest.raises(RuntimeError, match="没有可控制的脚本"):
        ANDROID_ENTRY["control_script"]("pause")


def test_run_script_supports_pause_and_single_step_controls():
    bridge = FakeBridge()
    cancellation = FakeCancellation()

    class StepProgress(FakeProgress):
        def onProgress(self, payload: str) -> None:
            super().onProgress(payload)
            event = json.loads(payload)
            if event.get("type") == "step" and event.get("index") == 1:
                paused = json.loads(ANDROID_ENTRY["control_script"]("pause"))
                assert paused["status"] == "pause"

                def release_two_steps() -> None:
                    ANDROID_ENTRY["control_script"]("step")
                    threading.Timer(
                        0.05,
                        lambda: ANDROID_ENTRY["control_script"]("step"),
                    ).start()

                threading.Timer(0.05, release_two_steps).start()

    progress = StepProgress(cancellation)
    source = json.dumps(
        {
            "version": 1,
            "name": "单步调试",
            "steps": [
                {"action": "tap", "params": {"x": 10, "y": 20}},
                {"action": "tap", "params": {"x": 30, "y": 40}},
                {"action": "tap", "params": {"x": 50, "y": 60}},
            ],
        }
    )

    result = json.loads(
        ANDROID_ENTRY["run_script"](bridge, source, cancellation, progress)
    )

    assert result["status"] == "completed"
    assert [event["index"] for event in progress.events if event["type"] == "step"] == [1, 2, 3]
    assert len(bridge.actions) == 3


def test_pending_breakpoint_can_be_toggled_before_script_starts():
    enabled = json.loads(ANDROID_ENTRY["control_script"]("toggle_breakpoint", 0))
    assert enabled["enabled"] is True
    assert enabled["pending"] is True

    disabled = json.loads(ANDROID_ENTRY["control_script"]("toggle_breakpoint", 0))
    assert disabled["enabled"] is False
    assert disabled["pending"] is True


def test_android_script_runner_executes_double_tap_as_two_native_taps(monkeypatch):
    from mobibot import device as device_module

    monkeypatch.setattr(device_module.time, "sleep", lambda _interval: None)
    bridge = FakeBridge()
    cancellation = FakeCancellation()
    progress = FakeProgress(cancellation)
    source = json.dumps(
        {
            "version": 1,
            "name": "Android 双击",
            "steps": [
                {
                    "action": "double_tap",
                    "params": {"x": 120, "y": 300, "interval": 0.15},
                }
            ],
        },
        ensure_ascii=False,
    )

    result = json.loads(
        ANDROID_ENTRY["run_script"](bridge, source, cancellation, progress)
    )

    assert result["status"] == "completed"
    assert result["executed_steps"] == 1
    assert bridge.actions == [
        ("tap", "android-local", 120, 300),
        ("tap", "android-local", 120, 300),
    ]


def test_android_script_runner_executes_drag_action_through_native_swipe_bridge():
    bridge = FakeBridge()
    cancellation = FakeCancellation()
    progress = FakeProgress(cancellation)
    source = json.dumps(
        {
            "version": 1,
            "name": "Android 拖动",
            "steps": [
                {
                    "action": "drag",
                    "params": {
                        "x1": 10, "y1": 20, "x2": 30, "y2": 40, "duration": 0.5
                    },
                }
            ],
        },
        ensure_ascii=False,
    )

    result = json.loads(
        ANDROID_ENTRY["run_script"](bridge, source, cancellation, progress)
    )

    assert result["status"] == "completed"
    assert result["executed_steps"] == 1
    assert bridge.actions == [
        ("swipe", "android-local", 10, 20, 30, 40, 500),
    ]


def test_task_scoped_control_rejects_old_and_idle_commands_during_new_script():
    bridge = FakeBridge()
    cancellation = FakeCancellation()
    observed = []

    class ScopedProgress(FakeProgress):
        def onProgress(self, payload: str) -> None:
            super().onProgress(payload)
            if self.events[-1]["type"] != "step" or observed:
                return
            with pytest.raises(RuntimeError, match="过期"):
                ANDROID_ENTRY["control_script"]("pause", None, "old-task")
            with pytest.raises(RuntimeError, match="过期"):
                ANDROID_ENTRY["control_script"]("toggle_breakpoint", 0, None)
            result = json.loads(ANDROID_ENTRY["control_script"]("resume", None, "current-task"))
            assert result["status"] == "resume"
            observed.append(True)

    source = json.dumps(
        {"version": 1, "name": "scoped", "steps": [{"action": "wait", "params": {"seconds": 0}}]}
    )
    outcome = json.loads(
        ANDROID_ENTRY["run_script"](
            bridge, source, cancellation, ScopedProgress(cancellation), task_id="current-task"
        )
    )
    assert outcome["status"] == "completed"
    assert observed == [True]
    with pytest.raises(RuntimeError, match="过期"):
        ANDROID_ENTRY["control_script"]("resume", None, "current-task")


def test_task_scoped_idle_breakpoint_toggle_remains_available():
    enabled = json.loads(ANDROID_ENTRY["control_script"]("toggle_breakpoint", 0, None))
    assert enabled["pending"] is True
    disabled = json.loads(ANDROID_ENTRY["control_script"]("toggle_breakpoint", 0, None))
    assert disabled["enabled"] is False


def test_interrupted_recording_review_entrypoint_survives_retry_and_requires_matching_ack():
    class RotatingBridge(FakeBridge):
        sizes = None

        def screen_size(self, serial):
            if self.sizes is not None:
                return next(self.sizes)
            return super().screen_size(serial)

    bridge = RotatingBridge()
    session = ANDROID_ENTRY["start_recording"](bridge)
    phone = ANDROID_ENTRY["create_phone"](bridge)
    phone.tap(12, 34)
    bridge.sizes = iter([(1080, 2400), (2400, 1080)])
    phone.tap(40, 50)
    bridge.sizes = None
    report = json.loads(ANDROID_ENTRY["stop_recording_report"](bridge, "录制复核"))
    assert report["session_id"] == session
    assert report["stop_reason"]
    assert json.loads(ANDROID_ENTRY["stop_recording_report"](bridge, "其他")) == report
    with pytest.raises(RuntimeError, match="尚待确认"):
        ANDROID_ENTRY["start_recording"](bridge)
    with pytest.raises(RuntimeError, match="身份已变化"):
        ANDROID_ENTRY["acknowledge_recording_report"](bridge, "wrong-session")
    assert json.loads(ANDROID_ENTRY["acknowledge_recording_report"](bridge, session)) == {
        "status": "acknowledged",
    }
    assert len(bridge.actions) == 2
    steps = json.loads(report["script_json"])["steps"]
    assert [step for step in steps if step["action"] != "wait"] == [
        {"action": "tap", "params": {"x": 12, "y": 34}},
    ]
    assert ANDROID_ENTRY["start_recording"](bridge) != session


def test_idle_android_phones_do_not_keep_recreated_native_hosts_alive():
    import gc
    import weakref

    refs = []
    for _ in range(200):
        bridge = FakeBridge()
        phone = ANDROID_ENTRY["create_phone"](bridge)
        assert ANDROID_ENTRY["create_phone"](bridge) is phone
        refs.append((weakref.ref(bridge), weakref.ref(phone)))
    del phone, bridge
    gc.collect()
    assert all(bridge() is None and phone() is None for bridge, phone in refs)


def test_active_and_pending_recording_stay_pinned_until_exact_ack():
    import gc
    import weakref

    bridge = FakeBridge()
    phone = ANDROID_ENTRY["create_phone"](bridge)
    ref = weakref.ref(phone)
    session = phone.start_recording()
    del phone
    gc.collect()
    assert ref() is not None
    ANDROID_ENTRY["pause_recording"](bridge)
    ANDROID_ENTRY["resume_recording"](bridge)
    ANDROID_ENTRY["create_phone"](bridge).tap(12, 34)
    report = json.loads(ANDROID_ENTRY["stop_recording_report"](bridge))
    assert report["session_id"] == session
    with pytest.raises(RuntimeError, match="身份已变化"):
        ANDROID_ENTRY["acknowledge_recording_report"](bridge, "wrong")
    gc.collect()
    assert ref() is not None
    assert json.loads(ANDROID_ENTRY["stop_recording_report"](bridge)) == report
    ANDROID_ENTRY["acknowledge_recording_report"](bridge, session)
    gc.collect()
    assert ref() is None


def test_legacy_recording_export_releases_phone_after_success():
    import gc
    import weakref

    bridge = FakeBridge()
    session = ANDROID_ENTRY["start_recording"](bridge)
    ref = weakref.ref(ANDROID_ENTRY["create_phone"](bridge))
    ANDROID_ENTRY["create_phone"](bridge).tap(12, 34)
    assert session
    ANDROID_ENTRY["stop_recording"](bridge)
    gc.collect()
    assert ref() is None


def test_idle_pending_breakpoint_rejects_unbounded_indices_without_mutation():
    for index in (None, True, -1, 10000, 10 ** 100):
        with pytest.raises(ValueError, match="范围"):
            ANDROID_ENTRY["control_script"]("toggle_breakpoint", index, None)
    enabled = json.loads(ANDROID_ENTRY["control_script"]("toggle_breakpoint", 9999, None))
    assert enabled["index"] == 10000 and enabled["enabled"] is True
    disabled = json.loads(ANDROID_ENTRY["control_script"]("toggle_breakpoint", 9999, None))
    assert disabled["enabled"] is False


def test_live_breakpoint_rejects_indices_outside_exact_running_plan():
    bridge = FakeBridge()
    cancellation = FakeCancellation()
    observed = []

    class Progress(FakeProgress):
        def onProgress(self, payload):
            super().onProgress(payload)
            event = json.loads(payload)
            if event["type"] == "step" and event["index"] == 1:
                for index in (True, -1, 1, 9999):
                    with pytest.raises(ValueError, match="范围"):
                        ANDROID_ENTRY["control_script"]("toggle_breakpoint", index, "bounded-task")
                observed.append(True)

    source = json.dumps({
        "version": 1, "name": "bounded",
        "steps": [{"action": "tap", "params": {"x": 1, "y": 2}}],
    })
    result = json.loads(ANDROID_ENTRY["run_script"](
        bridge, source, cancellation, Progress(cancellation), task_id="bounded-task",
    ))
    assert result["status"] == "completed"
    assert observed == [True]
    assert bridge.actions == [("tap", "android-local", 1, 2)]


def test_distinct_host_pending_breakpoints_and_active_ownership_are_isolated():
    source = json.dumps({
        "version": 1, "name": "host-scoped",
        "steps": [{"action": "tap", "params": {"x": 1, "y": 2}}],
    })
    host_a, host_b = "activity-A", "activity-B"

    def run(host, other, task_id):
        bridge = FakeBridge()
        cancellation = FakeCancellation()
        events = []

        class Progress(FakeProgress):
            def onProgress(self, payload):
                super().onProgress(payload)
                event = json.loads(payload)
                events.append(event["type"])
                if event["type"] == "breakpoint":
                    with pytest.raises(RuntimeError, match="其他宿主"):
                        ANDROID_ENTRY["control_script"]("resume", None, task_id, other)
                    ANDROID_ENTRY["control_script"]("resume", None, task_id, host)

        result = json.loads(ANDROID_ENTRY["run_script"](
            bridge, source, cancellation, Progress(cancellation),
            task_id=task_id, host_id=host,
        ))
        assert result["status"] == "completed"
        assert bridge.actions == [("tap", "android-local", 1, 2)]
        return events

    try:
        assert json.loads(ANDROID_ENTRY["control_script"](
            "toggle_breakpoint", 0, None, host_a,
        ))["enabled"]
        assert "breakpoint" not in run(host_b, host_a, "task-B")
        assert json.loads(ANDROID_ENTRY["control_script"](
            "toggle_breakpoint", 0, None, host_b,
        ))["enabled"]
        assert json.loads(ANDROID_ENTRY["clear_pending_script_breakpoints"](host_b))["removed"] == 1
        assert "breakpoint" in run(host_a, host_b, "task-A")
        assert "breakpoint" not in run(host_b, host_a, "task-B2")
    finally:
        ANDROID_ENTRY["clear_pending_script_breakpoints"](host_a)
        ANDROID_ENTRY["clear_pending_script_breakpoints"](host_b)


def test_recording_status_is_read_only_exact_host_and_survives_permission_loss():
    class Bridge(FakeBridge):
        ready = True
        def ensure_ready(self, serial):
            if not self.ready:
                raise RuntimeError("authorization revoked")
            super().ensure_ready(serial)

    bridge, other = Bridge(), Bridge()
    assert json.loads(ANDROID_ENTRY["recording_status"](bridge)) == {"status": "idle"}
    session = ANDROID_ENTRY["start_recording"](bridge)
    assert json.loads(ANDROID_ENTRY["recording_status"](bridge)) == {"status": "recording"}
    assert json.loads(ANDROID_ENTRY["recording_status"](other)) == {"status": "idle"}
    ANDROID_ENTRY["pause_recording"](bridge)
    bridge.ready = False
    assert json.loads(ANDROID_ENTRY["recording_status"](bridge)) == {"status": "paused"}
    report = json.loads(ANDROID_ENTRY["stop_recording_report"](bridge))
    assert report["session_id"] == session
    assert json.loads(ANDROID_ENTRY["recording_status"](bridge)) == {"status": "review"}
    ANDROID_ENTRY["acknowledge_recording_report"](bridge, session)
    assert json.loads(ANDROID_ENTRY["recording_status"](bridge)) == {"status": "idle"}
    assert bridge.actions == other.actions == []


def test_finalized_recording_host_freezes_without_exposing_or_discarding_content():
    bridge, other = FakeBridge(), FakeBridge()
    session = ANDROID_ENTRY["start_recording"](bridge)
    ANDROID_ENTRY["create_phone"](bridge).tap(12, 34)
    assert json.loads(ANDROID_ENTRY["finalize_recording_host"](other)) == {"status": "idle"}
    assert json.loads(ANDROID_ENTRY["finalize_recording_host"](bridge)) == {"status": "review"}
    assert json.loads(ANDROID_ENTRY["finalize_recording_host"](bridge)) == {"status": "review"}
    # Subsequent successful synthetic input is not added to a retired recorder.
    ANDROID_ENTRY["create_phone"](bridge).tap(56, 78)
    with pytest.raises(RuntimeError, match="尚待确认"):
        ANDROID_ENTRY["start_recording"](bridge)
    report = json.loads(ANDROID_ENTRY["stop_recording_report"](bridge))
    assert report["session_id"] == session and "界面已关闭" in report["stop_reason"]
    steps = json.loads(report["script_json"])["steps"]
    assert [step for step in steps if step["action"] != "wait"] == [
        {"action": "tap", "params": {"x": 12, "y": 34}},
    ]
    ANDROID_ENTRY["acknowledge_recording_report"](bridge, session)
    assert json.loads(ANDROID_ENTRY["recording_status"](bridge)) == {"status": "idle"}


def _retired_ids(host_id):
    return json.loads(ANDROID_ENTRY["list_retired_recording_sessions"](host_id))["sessions"]


def test_retired_recordings_require_explicit_exact_claim_and_ack():
    old, viewer_a, viewer_b = FakeBridge(), FakeBridge(), FakeBridge()
    session = ANDROID_ENTRY["start_recording"](old)
    ANDROID_ENTRY["create_phone"](old).tap(1, 2)
    assert _retired_ids("viewer-A") == []
    ANDROID_ENTRY["finalize_recording_host"](old)
    assert _retired_ids("viewer-A") == [session]
    with pytest.raises(RuntimeError):
        ANDROID_ENTRY["acknowledge_retired_recording_report"](session, "viewer-A")
    report = json.loads(ANDROID_ENTRY["inspect_retired_recording_report"](session, "viewer-A"))
    assert report["session_id"] == session
    assert _retired_ids("viewer-B") == []
    with pytest.raises(RuntimeError):
        ANDROID_ENTRY["inspect_retired_recording_report"](session, "viewer-B")
    with pytest.raises(RuntimeError):
        ANDROID_ENTRY["acknowledge_retired_recording_report"](session, "viewer-B")
    ANDROID_ENTRY["finalize_recording_host"](viewer_a, review_host_id="viewer-A")
    assert _retired_ids("viewer-B") == [session]
    reopened = json.loads(ANDROID_ENTRY["inspect_retired_recording_report"](session, "viewer-B"))
    assert reopened == report
    result = ANDROID_ENTRY["acknowledge_retired_recording_report"](session, "viewer-B")
    assert json.loads(result) == {"status": "acknowledged"}
    assert _retired_ids("viewer-A") == []
    assert json.loads(ANDROID_ENTRY["recording_status"](old)) == {"status": "idle"}
    assert json.loads(ANDROID_ENTRY["recording_status"](viewer_b)) == {"status": "idle"}


def test_pending_recording_capacity_does_not_evict_existing_evidence(monkeypatch):
    old, replacement = FakeBridge(), FakeBridge()
    registry = ANDROID_ENTRY["start_recording"].__globals__
    monkeypatch.setitem(
        registry, "_MAX_PINNED_RECORDING_HOSTS", len(registry["_RECORDING_PHONES"]) + 1,
    )
    session = ANDROID_ENTRY["start_recording"](old)
    ANDROID_ENTRY["finalize_recording_host"](old)
    with pytest.raises(RuntimeError, match="上限"):
        ANDROID_ENTRY["start_recording"](replacement)
    assert session in _retired_ids("reviewer")
    ANDROID_ENTRY["inspect_retired_recording_report"](session, "reviewer")
    ANDROID_ENTRY["acknowledge_retired_recording_report"](session, "reviewer")
    ANDROID_ENTRY["start_recording"](replacement)
    ANDROID_ENTRY["finalize_recording_host"](replacement)
    new_id = _retired_ids("reviewer")[-1]
    ANDROID_ENTRY["inspect_retired_recording_report"](new_id, "reviewer")
    ANDROID_ENTRY["acknowledge_retired_recording_report"](new_id, "reviewer")


def test_android_runtime_streams_long_loop_receipts_without_retaining_result_list(monkeypatch):
    import mobibot

    original = mobibot.ScriptRunner.run
    observed = []

    def run_streamed(self, *args, **kwargs):
        assert kwargs["collect_results"] is False
        result = original(self, *args, **kwargs)
        observed.append(len(result))
        return result

    monkeypatch.setattr(mobibot.ScriptRunner, "run", run_streamed)
    bridge = FakeBridge()
    cancellation = FakeCancellation()
    progress = FakeProgress(cancellation)
    source = json.dumps({
        "version": 1, "name": "streamed",
        "steps": [
            {"action": "repeat", "params": {"count": 20}},
            {"action": "wait", "params": {"seconds": 0}},
            {"action": "end_repeat", "params": {}},
        ],
    })
    result = json.loads(ANDROID_ENTRY["run_script"](bridge, source, cancellation, progress))
    assert result["status"] == "completed"
    assert result["executed_steps"] == result["results"] == 41
    assert len([event for event in progress.events if event["type"] == "step_result"]) == 41
    assert observed == [0]
    assert bridge.actions == []
