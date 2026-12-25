"""Single-step and pause controls must not retain stale execution permission."""

import threading

from mobibot.script import ScriptExecutionControl


def assert_no_pending_permit(control: ScriptExecutionControl) -> None:
    cancelled = threading.Event()
    ready = threading.Event()
    result = []

    def wait():
        ready.set()
        result.append(control.wait_for_permission(cancelled.is_set))

    worker = threading.Thread(target=wait)
    worker.start()
    try:
        assert ready.wait(1)
        worker.join(timeout=0.15)
        assert worker.is_alive(), "a stale permit released another step"
    finally:
        cancelled.set()
        worker.join(timeout=1)
    assert result == [False]


def test_repeated_step_clicks_keep_at_most_one_pending_permit():
    control = ScriptExecutionControl()
    control.pause()
    control.step()
    control.step()
    control.step()
    assert control.wait_for_permission()
    assert_no_pending_permit(control)


def test_pause_discards_unconsumed_single_step_permit():
    control = ScriptExecutionControl()
    control.pause()
    control.step()
    control.pause()
    assert_no_pending_permit(control)


def test_single_step_breakpoint_visit_can_break_again_after_loop():
    control = ScriptExecutionControl()
    control.add_breakpoint(1)
    hits = []
    cancelled = threading.Event()

    def on_breakpoint(index):
        hits.append(index)
        control.step()

    assert control.wait_for_permission(
        cancelled.is_set, step_index=1, on_breakpoint=on_breakpoint,
    )

    # Model a loop revisiting the same step. A stale paused-at index must
    # not suppress its new breakpoint event.
    result = []
    worker = threading.Thread(target=lambda: result.append(control.wait_for_permission(
        cancelled.is_set, step_index=1, on_breakpoint=on_breakpoint,
    )))
    worker.start()
    worker.join(timeout=1)
    if worker.is_alive():
        cancelled.set()
        worker.join(timeout=1)
    assert result == [True]
    assert hits == [1, 1]


def test_already_cancelled_boundary_does_not_publish_breakpoint():
    control = ScriptExecutionControl()
    control.add_breakpoint(1)
    hits = []
    assert not control.wait_for_permission(
        lambda: True, step_index=1, on_breakpoint=hits.append,
    )
    assert hits == []
