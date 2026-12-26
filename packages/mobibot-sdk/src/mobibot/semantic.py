"""已授权通道的语义事件接收端。仅在录制器所属线程调用。"""

from copy import copy
from dataclasses import replace
from time import monotonic_ns
from typing import Any

from mobibot.recording import OperationRecorder, RecordingCapacityError, RecordingEvent

_HEADER = {
    "version", "source", "session_id", "coordinate_precision", "replayable",
    "events", "dropped_events", "lost_since_cursor", "next_cursor", "has_more",
}
_FIELDS = {
    "sequence", "source", "action", "package_name", "elapsed_realtime_ns",
    "device_serial", "screen_width", "screen_height", "orientation",
    "coordinate_kind", "confidence",
}
_OPTIONAL = {"view_bounds", "scroll_x", "scroll_y", "max_scroll_x", "max_scroll_y"}
_ACTIONS = frozenset({
    "view_clicked",
    "view_scrolled",
    "touch_interaction_start",
    "touch_interaction_end",
})


def _check(valid: bool) -> None:
    if not valid:
        raise ValueError("语义事件批次、会话或序号无效")


def _number(value: object) -> int:
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError("语义事件计数或时间无效")
    return value


class SemanticReceiver:
    def __init__(self, recorder: OperationRecorder, android_session: str) -> None:
        _check(recorder.state == "recording" and bool(android_session.strip()))
        self._recorder = recorder
        self._desktop = recorder.snapshot().session_id
        self._android = android_session
        self._deadline = monotonic_ns() + 10_000_000_000
        self.cursor = 0
        self.lost = 0
        self._dropped = 0
        self._last_source_timestamp_ns: int | None = None
        self._source_elapsed_remainder_ns = 0

    def close(self) -> None:
        self._deadline = 0

    def accept(self, page: dict[str, Any], *, desktop_session: str) -> tuple[RecordingEvent, ...]:
        recorder = self._recorder
        now = monotonic_ns()
        if now >= self._deadline or recorder.state != "recording":
            self.close()
            raise RuntimeError("语义会话已关闭或心跳超时")
        _check(desktop_session == self._desktop == recorder._session_id)
        _check(isinstance(page, dict) and set(page) == _HEADER)
        _check(_number(page["version"]) == 1 and page["session_id"] == self._android)
        _check(page["source"] == "accessibility_semantic" and page["replayable"] is False)
        _check(page["coordinate_precision"] == "estimated_view_bounds_or_semantic_only")
        rows = page["events"]
        _check(isinstance(rows, list) and len(rows) <= 128)
        if len(rows) > recorder.remaining_event_capacity:
            self.close()
            raise RecordingCapacityError("语义批次超出录制剩余容量，已保留此前完整事件")
        dropped = _number(page["dropped_events"])
        base = max(self.cursor, dropped)
        _check(dropped >= self._dropped and (bool(rows) or dropped <= self.cursor))
        _check(_number(page["lost_since_cursor"]) == base - self.cursor)
        _check(_number(page["next_cursor"]) == base + len(rows))
        _check(type(page["has_more"]) is bool and (bool(rows) or not page["has_more"]))

        # 先在独立列表中验证整页，避免坏行导致部分写入。
        staged = copy(recorder)
        staged._events = []
        received = recorder._clock()
        last_source_timestamp = self._last_source_timestamp_ns
        elapsed_remainder_ns = self._source_elapsed_remainder_ns
        for index, row in enumerate(rows, base + 1):
            _check(isinstance(row, dict) and _FIELDS <= row.keys() <= _FIELDS | _OPTIONAL)
            _check(_number(row["sequence"]) == index and row["source"] == page["source"])
            _check(isinstance(row["action"], str) and row["action"] in _ACTIONS)
            bounded = "view_bounds" in row
            _check(not bounded or isinstance(row["view_bounds"], dict))
            _check(row["coordinate_kind"] == ("view_bounds" if bounded else "none"))
            _check(row["confidence"] == ("estimated" if bounded else "semantic_only"))
            metadata = {key: row[key] for key in _OPTIONAL & row.keys()}
            metadata["package_name"] = row["package_name"]
            source_timestamp = _number(row["elapsed_realtime_ns"])
            if last_source_timestamp is not None:
                _check(source_timestamp >= last_source_timestamp)
            metadata["source_elapsed_realtime_ns"] = source_timestamp
            event = staged.record_observation(
                row["action"], metadata, device_serial=row["device_serial"],
                screen_width=_number(row["screen_width"]),
                screen_height=_number(row["screen_height"]),
                orientation=row["orientation"], timestamp_ns=received,
            )
            if last_source_timestamp is not None:
                # Absolute Android and desktop clocks are unrelated. Preserve only
                # the monotonic interval between observations from this phone.
                # Carry sub-millisecond fractions across events/pages so repeated
                # flooring cannot systematically shorten the recorded timeline.
                elapsed_total_ns = source_timestamp - last_source_timestamp + elapsed_remainder_ns
                elapsed_ms, elapsed_remainder_ns = divmod(elapsed_total_ns, 1_000_000)
                staged._events[-1] = replace(event, elapsed_ms=elapsed_ms)
            last_source_timestamp = source_timestamp
        recorder._events.extend(staged._events)
        recorder._last_timestamp_ns = staged._last_timestamp_ns
        recorder._paused_total_ns = staged._paused_total_ns
        self.lost += base - self.cursor
        self.cursor = base + len(rows)
        self._dropped = dropped
        self._last_source_timestamp_ns = last_source_timestamp
        self._source_elapsed_remainder_ns = elapsed_remainder_ns
        self._deadline = now + 10_000_000_000
        return tuple(staged._events)
