from __future__ import annotations

import pytest
from mobibot.recording import OperationRecorder, RecordedAction, RecordingCapacityError


class FakeClock:
    def __init__(self) -> None:
        self.now = 1_000_000_000

    def __call__(self) -> int:
        return self.now

    def advance(self, milliseconds: int) -> None:
        self.now += milliseconds * 1_000_000


def make_recorder() -> tuple[OperationRecorder, FakeClock]:
    clock = FakeClock()
    recorder = OperationRecorder(clock)
    recorder.start("device-1", 1080, 2400, "portrait")
    return recorder, clock


def record_tap(recorder: OperationRecorder) -> None:
    recorder.record(
        RecordedAction.TAP,
        {"x": 120, "y": 300},
        device_serial="device-1",
        screen_width=1080,
        screen_height=2400,
        orientation="portrait",
    )


def test_records_order_and_monotonic_delay() -> None:
    recorder, clock = make_recorder()
    clock.advance(250)
    record_tap(recorder)
    clock.advance(500)
    recorder.record(
        "text",
        {"value": "中文输入"},
        device_serial="device-1",
        screen_width=1080,
        screen_height=2400,
        orientation="portrait",
    )
    snapshot = recorder.stop()
    assert [event.action for event in snapshot.events] == [
        RecordedAction.TAP,
        RecordedAction.TEXT,
    ]
    assert [event.elapsed_ms for event in snapshot.events] == [250, 500]


def test_pause_time_is_not_added_to_next_event() -> None:
    recorder, clock = make_recorder()
    clock.advance(100)
    record_tap(recorder)
    recorder.pause()
    clock.advance(10_000)
    recorder.resume()
    clock.advance(200)
    record_tap(recorder)
    assert recorder.stop().events[1].elapsed_ms == 200


def test_paused_recorder_rejects_events() -> None:
    recorder, _ = make_recorder()
    recorder.pause()
    with pytest.raises(RuntimeError):
        record_tap(recorder)


def test_rejects_other_device_and_orientation_change() -> None:
    recorder, _ = make_recorder()
    with pytest.raises(ValueError, match="设备"):
        recorder.record(
            "tap", {"x": 1, "y": 2}, device_serial="device-2",
            screen_width=1080, screen_height=2400, orientation="portrait",
        )
    with pytest.raises(ValueError, match="方向"):
        recorder.record(
            "tap", {"x": 1, "y": 2}, device_serial="device-1",
            screen_width=1080, screen_height=2400, orientation="landscape",
        )


def test_generates_editable_python_without_executing_it() -> None:
    recorder, clock = make_recorder()
    clock.advance(120)
    record_tap(recorder)
    clock.advance(300)
    recorder.record(
        "press", {"keycode": "BACK"}, device_serial="device-1",
        screen_width=1080, screen_height=2400, orientation="portrait",
    )
    recorder.stop()
    code = recorder.to_python()
    assert "phone.tap(120, 300)" in code
    assert "phone.press('BACK')" in code
    assert "time.sleep(0.300)" in code
    assert "请检查后再运行" in code


def test_rejects_invalid_coordinates_and_missing_fields() -> None:
    recorder, _ = make_recorder()
    with pytest.raises(ValueError):
        recorder.record(
            "tap", {"x": -1, "y": 2}, device_serial="device-1",
            screen_width=1080, screen_height=2400, orientation="portrait",
        )
    with pytest.raises(ValueError, match="缺少"):
        recorder.record(
            "swipe", {"x1": 1}, device_serial="device-1",
            screen_width=1080, screen_height=2400, orientation="portrait",
        )



def test_rejects_coordinates_outside_device_screen() -> None:
    recorder, _ = make_recorder()
    with pytest.raises(ValueError, match="屏幕范围"):
        recorder.record(
            "tap",
            {"x": 1080, "y": 200},
            device_serial="device-1",
            screen_width=1080,
            screen_height=2400,
            orientation="portrait",
        )


def test_removing_event_preserves_elapsed_time() -> None:
    recorder, clock = make_recorder()
    clock.advance(100)
    record_tap(recorder)
    clock.advance(200)
    record_tap(recorder)
    clock.advance(300)
    record_tap(recorder)
    recorder.stop()
    recorder.remove_event(1)
    events = recorder.snapshot().events
    assert len(events) == 2
    assert [event.elapsed_ms for event in events] == [100, 500]


def test_generated_code_requires_stopped_recording() -> None:
    recorder, _ = make_recorder()
    with pytest.raises(RuntimeError):
        recorder.to_python()



def test_uses_action_dispatch_timestamp_instead_of_completion_time() -> None:
    recorder, clock = make_recorder()
    dispatch_at = clock.now + 200_000_000
    clock.advance(500)
    event = recorder.record(
        "tap",
        {"x": 20, "y": 30},
        device_serial="device-1",
        screen_width=1080,
        screen_height=2400,
        orientation="portrait",
        timestamp_ns=dispatch_at,
    )

    assert event.timestamp_ns == dispatch_at
    assert event.elapsed_ms == 200


def test_rejects_action_timestamps_outside_monotonic_timeline() -> None:
    recorder, clock = make_recorder()
    with pytest.raises(ValueError, match="时间戳"):
        recorder.record(
            "tap",
            {"x": 20, "y": 30},
            device_serial="device-1",
            screen_width=1080,
            screen_height=2400,
            orientation="portrait",
            timestamp_ns=clock.now + 1,
        )

    clock.advance(100)
    record_tap(recorder)
    with pytest.raises(ValueError, match="时间戳"):
        recorder.record(
            "tap",
            {"x": 30, "y": 40},
            device_serial="device-1",
            screen_width=1080,
            screen_height=2400,
            orientation="portrait",
            timestamp_ns=clock.now - 200_000_000,
        )


@pytest.mark.parametrize(
    "action, params",
    [
        ("tap", {"x": 1, "y": 2, "duration": 0.5}),
        ("press", {"keycode": "BACK", "unexpected": True}),
        ("text", {"value": "hello", "secret": "ignored"}),
    ],
)
def test_rejects_unknown_recorded_action_parameters(action, params) -> None:
    recorder, _ = make_recorder()
    with pytest.raises(ValueError, match="未知参数"):
        recorder.record(
            action, params,
            device_serial="device-1",
            screen_width=1080,
            screen_height=2400,
            orientation="portrait",
        )


def test_rejects_empty_recorded_keycode() -> None:
    recorder, _ = make_recorder()
    with pytest.raises(ValueError, match="非空字符串"):
        recorder.record(
            "press", {"keycode": "   "},
            device_serial="device-1",
            screen_width=1080,
            screen_height=2400,
            orientation="portrait",
        )


def test_recorded_event_parameters_are_isolated_and_read_only() -> None:
    recorder, _ = make_recorder()
    source_params = {"x": 120, "y": 300}
    event = recorder.record(
        "tap",
        source_params,
        device_serial="device-1",
        screen_width=1080,
        screen_height=2400,
        orientation="portrait",
    )

    source_params["x"] = 999
    assert event.params["x"] == 120
    with pytest.raises(TypeError):
        event.params["x"] = 999  # type: ignore[index]
    assert recorder.snapshot().events[0].params["x"] == 120

def test_generates_valid_editable_script_json_with_timing_and_all_actions() -> None:
    recorder, clock = make_recorder()
    clock.advance(100)
    recorder.record(
        "tap", {"x": 12, "y": 34}, device_serial="device-1",
        screen_width=1080, screen_height=2400, orientation="portrait",
    )
    clock.advance(250)
    recorder.record(
        "long_press", {"x": 40, "y": 50, "duration": 1.2},
        device_serial="device-1", screen_width=1080, screen_height=2400,
        orientation="portrait",
    )
    clock.advance(300)
    recorder.record(
        "swipe", {"x1": 1, "y1": 2, "x2": 30, "y2": 40, "duration": 0.3},
        device_serial="device-1", screen_width=1080, screen_height=2400,
        orientation="portrait",
    )
    clock.advance(400)
    recorder.record(
        "press", {"keycode": "BACK"}, device_serial="device-1",
        screen_width=1080, screen_height=2400, orientation="portrait",
    )
    clock.advance(500)
    recorder.record(
        "text", {"value": "你好"}, device_serial="device-1",
        screen_width=1080, screen_height=2400, orientation="portrait",
    )
    recorder.stop()

    from mobibot.script import AutomationScript

    script = AutomationScript.from_json(recorder.to_script_json("录制流程"))
    assert script.name == "录制流程"
    assert [(step.action, step.params) for step in script.steps] == [
        ("wait", {"seconds": 0.1}),
        ("tap", {"x": 12, "y": 34}),
        ("wait", {"seconds": 0.25}),
        ("long_press", {"x": 40, "y": 50, "duration": 1.2}),
        ("wait", {"seconds": 0.3}),
        ("swipe", {"x1": 1, "y1": 2, "x2": 30, "y2": 40, "duration": 0.3}),
        ("wait", {"seconds": 0.4}),
        ("press", {"keycode": "BACK"}),
        ("wait", {"seconds": 0.5}),
        ("text", {"value": "你好"}),
    ]


def test_script_json_export_requires_stopped_recording() -> None:
    recorder, _ = make_recorder()
    with pytest.raises(RuntimeError):
        recorder.to_script_json()



def test_recorded_event_defaults_to_phone_api_source() -> None:
    recorder, _ = make_recorder()
    event = recorder.record(
        "tap", {"x": 10, "y": 20},
        device_serial="device-1", screen_width=1080, screen_height=2400,
        orientation="portrait",
    )
    assert event.source == "mobibot_api"


def test_desktop_injected_source_is_preserved_when_removing_neighbor() -> None:
    recorder, clock = make_recorder()
    clock.advance(100)
    recorder.record(
        "tap", {"x": 10, "y": 20},
        device_serial="device-1", screen_width=1080, screen_height=2400,
        orientation="portrait", source="desktop_injected",
    )
    clock.advance(200)
    recorder.record(
        "tap", {"x": 30, "y": 40},
        device_serial="device-1", screen_width=1080, screen_height=2400,
        orientation="portrait", source="desktop_injected",
    )
    recorder.stop()
    recorder.remove_event(0)
    assert recorder.snapshot().events[0].source == "desktop_injected"


def test_rejects_unknown_recording_event_source() -> None:
    recorder, _ = make_recorder()
    with pytest.raises(ValueError, match="事件来源"):
        recorder.record(
            "tap", {"x": 10, "y": 20},
            device_serial="device-1", screen_width=1080, screen_height=2400,
            orientation="portrait", source="raw_touch",
        )


def test_coordinate_events_expose_exact_device_logical_precision_and_replayability() -> None:
    recorder, _ = make_recorder()
    api_event = recorder.record(
        "tap", {"x": 10, "y": 20},
        device_serial="device-1", screen_width=1080, screen_height=2400,
        orientation="portrait",
    )
    desktop_event = recorder.record(
        "swipe", {"x1": 10, "y1": 20, "x2": 30, "y2": 40, "duration": 0.3},
        device_serial="device-1", screen_width=1080, screen_height=2400,
        orientation="portrait", source="desktop_injected",
    )
    text_event = recorder.record(
        "press", {"keycode": "BACK"},
        device_serial="device-1", screen_width=1080, screen_height=2400,
        orientation="portrait",
    )

    assert api_event.source == "mobibot_api"
    assert desktop_event.source == "desktop_injected"
    assert api_event.coordinate_precision == "device_logical_exact"
    assert desktop_event.coordinate_precision == "device_logical_exact"
    assert text_event.coordinate_precision == "not_applicable"
    assert all(event.replayable for event in (api_event, desktop_event, text_event))


def test_source_and_precision_metadata_survive_event_removal() -> None:
    recorder, clock = make_recorder()
    clock.advance(100)
    recorder.record(
        "tap", {"x": 10, "y": 20},
        device_serial="device-1", screen_width=1080, screen_height=2400,
        orientation="portrait", source="desktop_injected",
    )
    clock.advance(200)
    recorder.record(
        "tap", {"x": 30, "y": 40},
        device_serial="device-1", screen_width=1080, screen_height=2400,
        orientation="portrait", source="mobibot_api",
    )
    recorder.stop()
    recorder.remove_event(0)
    remaining = recorder.snapshot().events[0]
    assert remaining.source == "mobibot_api"
    assert remaining.coordinate_precision == "device_logical_exact"
    assert remaining.replayable is True


def test_records_accessibility_semantic_observation_without_claiming_replayability() -> None:
    recorder, clock = make_recorder()
    clock.advance(120)
    event = recorder.record_observation(
        "view_clicked",
        {
            "package_name": "com.example.app",
            "view_bounds": {"left": 10, "top": 20, "right": 110, "bottom": 70},
            "source_elapsed_realtime_ns": 987654321,
        },
        device_serial="device-1",
        screen_width=1080,
        screen_height=2400,
        orientation="portrait",
    )
    assert event.action is RecordedAction.OBSERVATION
    assert event.source == "accessibility_semantic"
    assert event.coordinate_precision == "estimated_view_bounds"
    assert event.replayable is False
    assert event.params["semantic_action"] == "view_clicked"
    assert event.params["package_name"] == "com.example.app"
    assert event.params["source_elapsed_realtime_ns"] == 987654321
    assert event.elapsed_ms == 120


def test_semantic_only_observation_has_no_fake_coordinates() -> None:
    recorder, _ = make_recorder()
    event = recorder.record_observation(
        "touch_interaction_start",
        {"package_name": "com.example.app"},
        device_serial="device-1",
        screen_width=1080,
        screen_height=2400,
        orientation="portrait",
    )
    assert event.coordinate_precision == "semantic_only"
    assert "view_bounds" not in event.params
    assert event.replayable is False


def test_semantic_observations_are_excluded_from_generated_scripts_but_keep_elapsed_time() -> None:
    recorder, clock = make_recorder()
    clock.advance(100)
    record_tap(recorder)
    clock.advance(250)
    recorder.record_observation(
        "view_scrolled",
        {"package_name": "com.example.app"},
        device_serial="device-1",
        screen_width=1080,
        screen_height=2400,
        orientation="portrait",
    )
    clock.advance(150)
    recorder.record(
        "press", {"keycode": "BACK"},
        device_serial="device-1", screen_width=1080, screen_height=2400,
        orientation="portrait",
    )
    recorder.stop()

    from mobibot.script import AutomationScript

    script = AutomationScript.from_json(recorder.to_script_json())
    assert [step.action for step in script.steps] == ["wait", "tap", "wait", "press"]
    assert script.steps[2].params == {"seconds": 0.4}
    code = recorder.to_python()
    assert "phone.tap(120, 300)" in code
    assert "phone.press('BACK')" in code
    assert "view_scrolled" not in code
    assert "time.sleep(0.400)" in code


@pytest.mark.parametrize(
    "semantic_action, metadata",
    [
        ("window_content_changed", {"package_name": "com.example.app"}),
        ("view_clicked", {"package_name": "com.example.app", "text": "secret"}),
        ("view_clicked", {"package_name": "com.example.app", "content_description": "secret"}),
    ],
)
def test_semantic_observations_reject_unknown_actions_and_sensitive_fields(
    semantic_action, metadata
) -> None:
    recorder, _ = make_recorder()
    with pytest.raises(ValueError):
        recorder.record_observation(
            semantic_action, metadata,
            device_serial="device-1", screen_width=1080, screen_height=2400,
            orientation="portrait",
        )


def test_semantic_observation_metadata_survives_neighbor_removal() -> None:
    recorder, clock = make_recorder()
    clock.advance(100)
    record_tap(recorder)
    clock.advance(200)
    recorder.record_observation(
        "view_clicked", {"package_name": "com.example.app"},
        device_serial="device-1", screen_width=1080, screen_height=2400,
        orientation="portrait",
    )
    clock.advance(300)
    record_tap(recorder)
    recorder.stop()
    recorder.remove_event(0)
    remaining = recorder.snapshot().events[0]
    assert remaining.action is RecordedAction.OBSERVATION
    assert remaining.source == "accessibility_semantic"
    assert remaining.replayable is False
    assert remaining.elapsed_ms == 300


def test_invalid_timeline_index_cannot_remove_or_retime_other_events() -> None:
    recorder, clock = make_recorder()
    clock.advance(100)
    record_tap(recorder)
    clock.advance(200)
    record_tap(recorder)
    before = recorder.stop()
    for index in (-1, True, 2):
        with pytest.raises(IndexError):
            recorder.remove_event(index)
        assert recorder.snapshot() == before
    recorder.remove_event(1)
    assert recorder.snapshot().events == before.events[:1]


def test_late_dispatch_from_paused_interval_cannot_enter_resumed_recording() -> None:
    recorder, clock = make_recorder()
    clock.advance(100)
    record_tap(recorder)
    recorder.pause()
    clock.advance(300)
    old_dispatch = clock.now
    clock.advance(700)
    recorder.resume()
    clock.advance(50)
    with pytest.raises(ValueError, match="时间戳"):
        recorder.record(
            "tap", {"x": 1, "y": 2}, device_serial="device-1",
            screen_width=1080, screen_height=2400, orientation="portrait",
            timestamp_ns=old_dispatch,
        )
    record_tap(recorder)
    assert [event.elapsed_ms for event in recorder.stop().events] == [100, 50]


def test_observation_cannot_enter_replayable_action_entry() -> None:
    recorder, _ = make_recorder()
    with pytest.raises(ValueError, match="不可回放"):
        recorder.record(
            "observation", {}, device_serial="device-1",
            screen_width=1080, screen_height=2400, orientation="portrait",
        )
    assert recorder.snapshot().events == ()


def test_serial_metadata_cannot_escape_generated_python_comment() -> None:
    recorder = OperationRecorder()
    with pytest.raises(ValueError, match="控制字符"):
        recorder.start("device-1\nraise RuntimeError('inert test')", 100, 200)
    assert recorder.state == "idle"
    recorder.start("device-1", 100, 200)
    recorder.stop()
    compile(recorder.to_python(), "<recorded>", "exec")


def test_observation_bounds_are_deeply_read_only_and_source_is_detached() -> None:
    recorder, _ = make_recorder()
    bounds = {"left": 10, "top": 20, "right": 110, "bottom": 70}
    event = recorder.record_observation(
        "view_clicked", {"package_name": "com.example.app", "view_bounds": bounds},
        device_serial="device-1", screen_width=1080, screen_height=2400,
        orientation="portrait",
    )
    bounds["left"] = 999
    assert event.params["view_bounds"]["left"] == 10
    with pytest.raises(TypeError):
        event.params["view_bounds"]["left"] = 999
    assert recorder.snapshot().events[0].params["view_bounds"]["left"] == 10
    assert event.replayable is False


@pytest.mark.parametrize("metadata", [
    {"package_name": "arbitrary message contents"},
    {"package_name": "com.example.app\ntext"},
    {"package_name": "a" * 256},
    {"package_name": "com.example.app", "source_elapsed_realtime_ns": 2**63},
    {"package_name": "com.example.app", "scroll_x": 2**31},
])
def test_observation_rejects_non_package_text_and_unbounded_numeric_metadata(metadata) -> None:
    recorder, _ = make_recorder()
    with pytest.raises(ValueError):
        recorder.record_observation(
            "view_scrolled", metadata, device_serial="device-1",
            screen_width=1080, screen_height=2400, orientation="portrait",
        )
    assert recorder.snapshot().events == ()


def test_recording_capacity_rejects_next_event_without_losing_prior_actions(monkeypatch) -> None:
    monkeypatch.setattr(OperationRecorder, "MAX_EVENTS", 3)
    recorder, clock = make_recorder()
    for _ in range(3):
        clock.advance(50)
        record_tap(recorder)
    before = recorder.snapshot()
    clock.advance(50)
    with pytest.raises(RecordingCapacityError, match="事件达到上限"):
        record_tap(recorder)
    assert recorder.snapshot() == before
    assert recorder.remaining_event_capacity == 0
    recorder.stop()
    from mobibot.script import AutomationScript
    assert len(AutomationScript.from_json(recorder.to_script_json()).steps) == 6
    recorder.start("device-1", 1080, 2400, "portrait")
    assert recorder.remaining_event_capacity == 3


def test_utf8_export_budget_and_rejected_large_text_are_atomic(monkeypatch) -> None:
    monkeypatch.setattr(OperationRecorder, "MAX_SCRIPT_BYTES", 6_000)
    monkeypatch.setattr(OperationRecorder, "MAX_TEXT_BYTES", 200)
    recorder, clock = make_recorder()
    clock.advance(100)
    record_tap(recorder)
    before = recorder.snapshot()
    with pytest.raises(RecordingCapacityError, match="单个录制文本"):
        recorder.record("text", {"value": "中" * 100}, device_serial="device-1",
                        screen_width=1080, screen_height=2400, orientation="portrait")
    assert recorder.snapshot() == before
    count = 0
    while True:
        saved = recorder.snapshot()
        try:
            recorder.record("text", {"value": "中" * 50}, device_serial="device-1",
                            screen_width=1080, screen_height=2400, orientation="portrait")
        except RecordingCapacityError:
            assert recorder.snapshot() == saved
            break
        count += 1
        assert count < 100
    assert count > 0
    recorder.stop()
    assert len(recorder.to_script_json().encode("utf-8")) <= 6_000
