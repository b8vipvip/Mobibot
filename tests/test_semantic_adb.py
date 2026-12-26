import json
import os
import socket
import unittest
from threading import Event
from unittest.mock import patch

from mobibot.models import DeviceInfo, DeviceState
from mobibot.recording import OperationRecorder
from mobibot.semantic_adb import AdbSemanticSession


class TransportTest(unittest.TestCase):
    def test_fragmented_transport(self):
        recorder = OperationRecorder()
        recorder.start("phone", 100, 200, "portrait")
        session = "00000000-0000-4000-8000-000000000001"
        page = dict(version=1, source="accessibility_semantic", session_id=session,
                    coordinate_precision="estimated_view_bounds_or_semantic_only",
                    replayable=False, dropped_events=0, lost_since_cursor=0,
                    next_cursor=1, has_more=False,
                    events=[dict(sequence=1, source="accessibility_semantic",
                                 action="view_clicked", package_name="app",
                                 device_serial="android-local", screen_width=100,
                                 screen_height=200, orientation="portrait",
                                 coordinate_kind="none", confidence="semantic_only",
                                 elapsed_realtime_ns=99)])
        payload = json.dumps(page).encode()
        data = b"OKAYOKAY" + session.encode() + len(payload).to_bytes(4, "big") + payload
        with patch("socket.create_connection") as connect:
            sock = connect.return_value
            sock.recv.side_effect = [bytes([n]) for n in data] + [b""]
            bridge = AdbSemanticSession(recorder, "0123456789000000")
            self.assertEqual(bridge.poll()[0].device_serial, "phone")
            sock.sendall.assert_any_call(b"0014host:transport:phone")
            with self.assertRaises(ConnectionError):
                bridge.poll()
            sock.close.assert_called_once()

    def test_denied(self):
        recorder = OperationRecorder()
        recorder.start("phone", 100, 200)
        with patch("socket.create_connection") as connect:
            connect.return_value.recv.return_value = b"FAIL"
            with self.assertRaises(ConnectionError):
                AdbSemanticSession(recorder, "0" * 16)
            connect.return_value.close.assert_called_once()


    def test_cancel_before_connect_does_not_open_socket(self):
        recorder = OperationRecorder()
        recorder.start("phone", 100, 200)
        cancelled = Event()
        cancelled.set()
        with patch("socket.create_connection") as connect:
            with self.assertRaisesRegex(RuntimeError, "取消"):
                AdbSemanticSession(recorder, "0" * 16, cancel_event=cancelled)
            connect.assert_not_called()

    def test_cancel_during_connection_aborts_before_pairing(self):
        recorder = OperationRecorder()
        recorder.start("phone", 100, 200)
        cancelled = Event()

        def stop(transport):
            cancelled.set()
            transport.abort_transport()

        with patch("socket.create_connection") as connect:
            sock = connect.return_value
            with self.assertRaisesRegex(RuntimeError, "取消"):
                AdbSemanticSession(
                    recorder, "0" * 16, cancel_event=cancelled, on_connected=stop,
                )
            sock.sendall.assert_not_called()
            sock.shutdown.assert_called_once_with(socket.SHUT_RDWR)
            sock.close.assert_called_once()

    def test_cancel_during_payload_never_returns_late_events(self):
        recorder = OperationRecorder()
        recorder.start("phone", 100, 200)
        cancelled = Event()
        session = "00000000-0000-4000-8000-000000000001"
        payload = json.dumps({"events": [{"device_serial": "android-local"}]}).encode()
        with patch("socket.create_connection") as connect:
            sock = connect.return_value
            sock.recv.side_effect = [b"OKAY", b"OKAY", session.encode()]
            bridge = AdbSemanticSession(recorder, "0" * 16, cancel_event=cancelled)
            fragments = iter([len(payload).to_bytes(4, "big"), payload])

            def receive(size):
                value = next(fragments)
                if value == payload:
                    cancelled.set()
                    bridge.abort_transport()
                return value

            sock.recv.side_effect = receive
            with self.assertRaisesRegex(RuntimeError, "取消"):
                bridge.read_page(0)
            sock.shutdown.assert_called_once_with(socket.SHUT_RDWR)
            sock.close.assert_called_once()
            with self.assertRaisesRegex(RuntimeError, "关闭"):
                bridge.read_page(0)

    def test_malformed_page_closes_transport_without_returning_partial_rows(self):
        recorder = OperationRecorder()
        recorder.start("phone", 100, 200)
        session = "00000000-0000-4000-8000-000000000001"
        payload = json.dumps({"events": [{"device_serial": "android-local"}, None]}).encode()
        with patch("socket.create_connection") as connect:
            sock = connect.return_value
            sock.recv.side_effect = [
                b"OKAY", b"OKAY", session.encode(), len(payload).to_bytes(4, "big"), payload,
            ]
            bridge = AdbSemanticSession(recorder, "0" * 16)
            with self.assertRaisesRegex(ValueError, "来源或批次"):
                bridge.read_page(0)
            sock.close.assert_called_once()

    def test_fragmented_page_cannot_extend_the_total_deadline(self):
        recorder = OperationRecorder()
        recorder.start("phone", 100, 200)
        session = "00000000-0000-4000-8000-000000000001"
        payload = b'{"events":[]}'
        clock = [0.0]
        with (patch("socket.create_connection") as connect,
              patch("mobibot.semantic_adb.monotonic", lambda: clock[0], create=True)):
            sock = connect.return_value
            sock.recv.side_effect = [b"OKAY", b"OKAY", session.encode()]
            bridge = AdbSemanticSession(recorder, "0" * 16)
            data = iter(len(payload).to_bytes(4, "big") + payload)

            def drip(size):
                clock[0] += 1.1
                return bytes([next(data)])

            sock.recv.side_effect = drip
            with self.assertRaisesRegex(TimeoutError, "时间限制"):
                bridge.read_page(0)
            self.assertLess(clock[0], 4.0)
            sock.close.assert_called_once()

    def test_page_rows_must_keep_the_android_local_transport_identity(self):
        for row in (
            {"device_serial": "phone"},
            {"device_serial": None},
            {"device_serial": "android-local", "extra": "unexpected"},
        ):
            with self.subTest(row=row):
                recorder = OperationRecorder()
                recorder.start("phone", 100, 200)
                session = "00000000-0000-4000-8000-000000000001"
                payload = json.dumps({"events": [row]}).encode()
                with patch("socket.create_connection") as connect:
                    sock = connect.return_value
                    sock.recv.side_effect = [
                        b"OKAY", b"OKAY", session.encode(),
                        len(payload).to_bytes(4, "big"), payload,
                    ]
                    bridge = AdbSemanticSession(recorder, "0" * 16)
                    with self.assertRaisesRegex(ValueError, "来源或批次"):
                        bridge.read_page(0)
                    sock.close.assert_called_once()

    def test_page_duplicate_fields_and_nonfinite_values_are_rejected(self):
        for payload in (
            b'{"events":[{"device_serial":"other","device_serial":"android-local"}]}',
            b'{"events":[],"events":[]}',
            b'{"events":[],"unused":NaN}',
            b'{"events":[],"unused":1e999}',
        ):
            with self.subTest(payload=payload):
                recorder = OperationRecorder()
                recorder.start("phone", 100, 200)
                session = "00000000-0000-4000-8000-000000000001"
                with patch("socket.create_connection") as connect:
                    sock = connect.return_value
                    sock.recv.side_effect = [
                        b"OKAY", b"OKAY", session.encode(),
                        len(payload).to_bytes(4, "big"), payload,
                    ]
                    bridge = AdbSemanticSession(recorder, "0" * 16)
                    with self.assertRaises(ValueError):
                        bridge.read_page(0)
                    sock.close.assert_called_once()


    def test_approved_transport_uses_exact_selector_without_serial_fallback(self):
        recorder = OperationRecorder()
        recorder.start("phone", 100, 200)
        approved = DeviceInfo("phone", DeviceState.DEVICE, transport_id="7")
        session = "00000000-0000-4000-8000-000000000001"
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("mobibot.semantic_adb.AdbClient") as adb,
            patch("socket.create_connection") as connect,
        ):
            adb.return_value.list_devices.return_value = [approved]
            sock = connect.return_value
            sock.recv.side_effect = [b"OKAY", b"OKAY", session.encode()]
            bridge = AdbSemanticSession(recorder, "0" * 16, approved_device=approved)
            self.assertEqual(
                sock.sendall.call_args_list[0].args[0], b"0013host:transport-id:7"
            )
            bridge.close()
            # Refusal must close without trying a serial selector or sending a code.
            sock.reset_mock()
            sock.recv.side_effect = [b"FAIL"]
            with self.assertRaises(ConnectionError):
                AdbSemanticSession(recorder, "0" * 16, approved_device=approved)
            sock.sendall.assert_called_once_with(b"0013host:transport-id:7")
            sock.close.assert_called_once()

    def test_transport_change_or_revocation_before_pairing_opens_no_socket(self):
        recorder = OperationRecorder()
        recorder.start("phone", 100, 200)
        approved = DeviceInfo("phone", DeviceState.DEVICE, transport_id="7")
        for current in (
            DeviceInfo("phone", DeviceState.DEVICE, transport_id="8"),
            DeviceInfo("phone", DeviceState.UNAUTHORIZED, transport_id="7"),
            DeviceInfo("other", DeviceState.DEVICE, transport_id="7"),
        ):
            with (
                self.subTest(current=current),
                patch.dict(os.environ, {}, clear=True),
                patch("mobibot.semantic_adb.AdbClient") as adb,
                patch("socket.create_connection") as connect,
            ):
                adb.return_value.list_devices.return_value = [current]
                with self.assertRaises(ConnectionError):
                    AdbSemanticSession(recorder, "0" * 16, approved_device=approved)
                connect.assert_not_called()

    def test_nonlocal_server_config_never_sends_pairing_credentials(self):
        recorder = OperationRecorder()
        recorder.start("phone", 100, 200)
        for env in (
            {"ADB_SERVER_SOCKET": "tcp:192.0.2.1:5037"},
            {"ANDROID_ADB_SERVER_PORT": "5038"},
            {"ANDROID_ADB_SERVER_ADDRESS": "192.0.2.1"},
        ):
            with (
                self.subTest(env=env),
                patch.dict(os.environ, env, clear=True),
                patch("socket.create_connection") as connect,
            ):
                with self.assertRaisesRegex(ValueError, "本机 ADB"):
                    AdbSemanticSession(recorder, "0" * 16)
                connect.assert_not_called()
