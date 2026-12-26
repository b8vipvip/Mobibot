import unittest
from unittest.mock import patch

from mobibot.recording import OperationRecorder, RecordingCapacityError
from mobibot.semantic import SemanticReceiver


class SemanticTest(unittest.TestCase):
    def setUp(self):
        self.rec = OperationRecorder(lambda: 123)
        self.sid = self.rec.start("a", 100, 200, "portrait")
        self.rx = SemanticReceiver(self.rec, "android")
        row = dict(source="accessibility_semantic", action="view_clicked", package_name="app",
                   device_serial="a", screen_width=100, screen_height=200,
                   orientation="portrait", coordinate_kind="none", confidence="semantic_only",
                   elapsed_realtime_ns=999)
        self.page = dict(version=1, source="accessibility_semantic", session_id="android",
                         coordinate_precision="estimated_view_bounds_or_semantic_only",
                         replayable=False, dropped_events=1, lost_since_cursor=1,
                         next_cursor=3, has_more=False,
                         events=[dict(row, sequence=i) for i in (2, 3)])

    def receive(self):
        return self.rx.accept(self.page, desktop_session=self.sid)

    def test_loss_and_duplicate(self):
        first, second = self.receive()
        self.assertFalse(first.replayable)
        self.assertEqual(second.timestamp_ns, 123)
        self.assertEqual(first.params["source_elapsed_realtime_ns"], 999)
        self.assertEqual((self.rx.cursor, self.rx.lost), (3, 1))
        with self.assertRaises(ValueError):
            self.receive()
        self.assertEqual(len(self.rec.snapshot().events), 2)

    def test_atomic(self):
        changes = (
            dict(text="x"), dict(sequence=2), dict(device_serial="b"),
            dict(elapsed_realtime_ns=998),
        )
        for change in changes:
            self.setUp()
            self.page["events"][1].update(change)
            with self.assertRaises(ValueError):
                self.receive()
            self.assertEqual(self.rec.snapshot().events, ())
            self.assertEqual(self.rx.cursor, 0)

    def test_view_bounds_require_exact_integer_screen_coordinates_atomically(self):
        invalid_bounds = (
            {"left": 1, "top": 2, "right": 30},  # missing bottom
            {"left": 1, "top": 2, "right": 30, "bottom": 40, "text": "private"},
            {"left": True, "top": 2, "right": 30, "bottom": 40},
            {"left": -1, "top": 2, "right": 30, "bottom": 40},
            {"left": 31, "top": 2, "right": 30, "bottom": 40},
            {"left": 1, "top": 2, "right": 101, "bottom": 40},
            {"left": 1, "top": 2, "right": 30, "bottom": 201},
        )
        for bounds in invalid_bounds:
            with self.subTest(bounds=bounds):
                self.setUp()
                row = self.page["events"][0]
                row["view_bounds"] = bounds
                row["coordinate_kind"] = "view_bounds"
                row["confidence"] = "estimated"
                with self.assertRaises(ValueError):
                    self.receive()
                self.assertEqual(self.rec.snapshot().events, ())
                self.assertEqual((self.rx.cursor, self.rx.lost), (0, 0))
                self.assertIsNone(self.rx._last_source_timestamp_ns)

    def test_valid_view_bounds_are_preserved_as_immutable_observation(self):
        self.page["events"] = [self.page["events"][0]]
        self.page["next_cursor"] = 2
        row = self.page["events"][0]
        row["view_bounds"] = {"left": 1, "top": 2, "right": 30, "bottom": 40}
        row["coordinate_kind"] = "view_bounds"
        row["confidence"] = "estimated"
        event, = self.receive()
        bounds = event.params["view_bounds"]
        self.assertEqual(dict(bounds), {"left": 1, "top": 2, "right": 30, "bottom": 40})
        with self.assertRaises(TypeError):
            bounds["left"] = 99
        self.assertEqual(self.rx.cursor, 2)

    def test_sessions(self):
        with self.assertRaises(ValueError):
            self.rx.accept(self.page, desktop_session="old")
        self.page["session_id"] = "old"
        with self.assertRaises(ValueError):
            self.receive()
        self.rx.close()
        with self.assertRaises(RuntimeError):
            self.receive()

    def test_timeout(self):
        with patch("mobibot.semantic.monotonic_ns", return_value=10**20):
            with self.assertRaises(RuntimeError):
                self.receive()

    def test_empty_heartbeat_page_keeps_cursor_and_rejects_false_more_flag(self):
        self.page["dropped_events"] = 0
        self.page["lost_since_cursor"] = 0
        self.page["next_cursor"] = 0
        self.page["events"] = []
        self.page["has_more"] = True
        with self.assertRaises(ValueError):
            self.receive()
        self.assertEqual((self.rx.cursor, self.rx.lost), (0, 0))
        self.assertEqual(self.rec.snapshot().events, ())

        self.page["has_more"] = False
        self.assertEqual(self.receive(), ())
        self.assertEqual((self.rx.cursor, self.rx.lost), (0, 0))
        self.assertEqual(self.rec.snapshot().events, ())
        self.assertIsNone(self.rx._last_source_timestamp_ns)


    def test_source_intervals_are_preserved_within_and_across_pages(self):
        self.page["events"][0]["elapsed_realtime_ns"] = 100_000_000
        self.page["events"][1]["elapsed_realtime_ns"] = 102_500_000
        first_page = self.receive()
        self.assertEqual(first_page[0].elapsed_ms, 0)
        self.assertEqual(first_page[1].elapsed_ms, 2)

        self.page["dropped_events"] = 1
        self.page["lost_since_cursor"] = 0
        self.page["next_cursor"] = 4
        self.page["events"] = [
            dict(self.page["events"][1], sequence=4, elapsed_realtime_ns=108_000_000),
        ]
        second_page = self.receive()
        self.assertEqual(second_page[0].elapsed_ms, 6)
        self.assertEqual(self.rx.cursor, 4)

        self.rec.record(
            "tap", {"x": 10, "y": 20}, device_serial="a",
            screen_width=100, screen_height=200, orientation="portrait",
            timestamp_ns=123,
        )
        self.rec.stop()
        from mobibot.script import AutomationScript
        script = AutomationScript.from_json(self.rec.to_script_json())
        self.assertEqual(script.steps[0].action, "wait")
        self.assertEqual(script.steps[0].params["seconds"], 0.008)
        self.assertEqual(script.steps[1].action, "tap")


    def test_submillisecond_intervals_keep_fractional_time_across_pages(self):
        self.page["events"][0]["elapsed_realtime_ns"] = 100_000_000
        self.page["events"][1]["elapsed_realtime_ns"] = 100_600_000
        first_page = self.receive()
        self.assertEqual([event.elapsed_ms for event in first_page], [0, 0])
        self.assertEqual(self.rx._source_elapsed_remainder_ns, 600_000)

        # Empty pages must not discard the fractional source-clock remainder.
        self.page["dropped_events"] = 1
        self.page["lost_since_cursor"] = 0
        self.page["next_cursor"] = 3
        self.page["events"] = []
        self.page["has_more"] = False
        self.receive()
        self.assertEqual(self.rx._source_elapsed_remainder_ns, 600_000)

        self.page["next_cursor"] = 4
        self.page["events"] = [
            dict(self.page["events"][-1] if self.page["events"] else
                 dict(source="accessibility_semantic", action="view_clicked",
                      package_name="app", device_serial="a", screen_width=100,
                      screen_height=200, orientation="portrait",
                      coordinate_kind="none", confidence="semantic_only"),
                 sequence=4, elapsed_realtime_ns=101_200_000),
        ]
        third_page = self.receive()
        self.assertEqual(third_page[0].elapsed_ms, 1)
        self.assertEqual(self.rx._source_elapsed_remainder_ns, 200_000)

    def test_rejected_page_does_not_commit_fractional_remainder(self):
        self.page["events"][0]["elapsed_realtime_ns"] = 100_000_000
        self.page["events"][1]["elapsed_realtime_ns"] = 100_600_000
        self.page["events"][1]["device_serial"] = "other"
        with self.assertRaises(ValueError):
            self.receive()
        self.assertEqual(self.rx._source_elapsed_remainder_ns, 0)
        self.assertIsNone(self.rx._last_source_timestamp_ns)
        self.assertEqual(self.rx.cursor, 0)

    def test_out_of_order_android_source_timestamps_reject_entire_page(self):
        self.page["events"][0]["elapsed_realtime_ns"] = 200
        self.page["events"][1]["elapsed_realtime_ns"] = 199
        with self.assertRaises(ValueError):
            self.receive()
        self.assertEqual(self.rec.snapshot().events, ())
        self.assertEqual(self.rx.cursor, 0)
        self.assertIsNone(self.rx._last_source_timestamp_ns)

    def test_large_android_drop_counter_uses_64_bit_cursor_accounting(self):
        dropped = 2**31 + 17
        self.page["dropped_events"] = dropped
        self.page["lost_since_cursor"] = dropped
        self.page["next_cursor"] = dropped + 2
        self.page["events"] = [
            dict(self.page["events"][0], sequence=dropped + 1),
            dict(self.page["events"][1], sequence=dropped + 2),
        ]
        accepted = self.receive()
        self.assertEqual(len(accepted), 2)
        self.assertEqual((self.rx.cursor, self.rx.lost), (dropped + 2, dropped))


    def test_unknown_semantic_actions_reject_entire_page(self):
        for action in ("tap", "VIEW_CLICKED", 7, None, ["view_clicked"]):
            self.setUp()
            self.page["events"][0]["action"] = action
            with self.assertRaises(ValueError):
                self.receive()
            self.assertEqual(self.rec.snapshot().events, ())
            self.assertEqual((self.rx.cursor, self.rx.lost), (0, 0))
            self.assertIsNone(self.rx._last_source_timestamp_ns)

    def test_capacity_rejects_whole_page_without_advancing_cursor(self):
        with patch.object(OperationRecorder, "MAX_EVENTS", 2):
            self.rec.record_observation(
                "view_clicked", {"package_name": "app"},
                device_serial="a", screen_width=100, screen_height=200,
                orientation="portrait",
            )
            before = self.rec.snapshot()
            with self.assertRaises(RecordingCapacityError):
                self.receive()
            self.assertEqual(self.rec.snapshot(), before)
            self.assertEqual((self.rx.cursor, self.rx.lost), (0, 0))
            with self.assertRaises(RuntimeError):
                self.receive()
