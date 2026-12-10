"""원본 SDK의 frame 공유·조립·종료 문제를 실제 packet과 socket으로 재현합니다."""
import json
import queue
import socket
import struct
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vendor.libsoslab_ml import LidarML


def packet(frame, row, depth=100, intensity=5, flags=0x20):
    # 문서의 32-byte header + 192개의 16-byte pixel을 독립적으로 구성합니다.
    # 0x20은 ambient만 비활성화한 Single Echo 기본 frame입니다.
    header = struct.pack('<8sQQBBB5x', b'LIDARPKT', (11 << 32) | row, 0, flags, frame, row)
    return header + struct.pack('<IH2xQ', depth, intensity, 0) * 192


class FakeSensor:
    """TCP 제어 ACK만 응답하는 loopback 장치입니다. UDP는 보내지 않습니다."""
    def __init__(self, response=None, require_idle=False):
        self.response = response or {'json_ack': True}
        self.require_idle = require_idle
        self.streaming = require_idle
        self.commands = []
        self.stop_event = threading.Event()
        self.listener = socket.socket()
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen()
        self.listener.settimeout(0.1)
        self.address = self.listener.getsockname()
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        connection = None
        try:
            while not self.stop_event.is_set():
                try:
                    connection, _ = self.listener.accept()
                    break
                except socket.timeout:
                    continue
            if connection is None:
                return
            connection.settimeout(0.1)
            text = ''
            while not self.stop_event.is_set():
                try:
                    chunk = connection.recv(4096)
                except socket.timeout:
                    continue
                if not chunk:
                    return
                text += chunk.decode()
                try:
                    command, consumed = json.JSONDecoder().raw_decode(text)
                except json.JSONDecodeError:
                    continue
                self.commands.append(command)
                text = text[consumed:]
                response = self.response
                if self.require_idle:
                    if command.get('command') == 'stop':
                        self.streaming = False
                    elif command.get('command') == 'run':
                        self.streaming = True
                    elif 'PL_Reg' in command and self.streaming:
                        response = {'json_ack': False}
                payload = json.dumps(response).encode()
                split = len(payload) // 2
                connection.sendall(payload[:split])
                time.sleep(0.005)
                connection.sendall(payload[split:])
        except OSError:
            pass
        finally:
            if connection is not None:
                connection.close()

    def close(self):
        self.stop_event.set()
        self.listener.close()
        self.thread.join(timeout=1)


class PacketTests(unittest.TestCase):
    def setUp(self):
        self.lidar = LidarML()
        self.addCleanup(self.lidar.disconnect)

    def frame(self, frame_id, depth=100):
        for row in range(56):
            self.lidar._process_packet(packet(frame_id, row, depth), 1000 + row)

    def test_new_socket_is_not_a_connected_sensor(self):
        self.assertFalse(self.lidar.is_connected())

    def test_complete_scene_has_flat_data_and_original_receipt_time(self):
        self.frame(7)
        scene = self.lidar.get_scene(timeout=0)
        self.assertEqual((scene.frame_id, scene.rows, scene.cols), (7, 56, 192))
        self.assertEqual(len(scene.depth_image), 10752)
        self.assertEqual(scene.depth_image[192], 100)
        self.assertEqual(scene.intensity_image[192], 5)
        self.assertEqual(scene.frame_received_monotonic_ns, 1055)
        self.assertEqual(scene.timestamp_raw[0], 11 << 32)
        self.assertEqual(scene.frame_integrity, 'VERIFIED')

    def test_consumed_snapshot_is_not_changed_by_next_frame(self):
        self.frame(7, depth=100)
        first = self.lidar.get_scene(timeout=0)
        self.frame(8, depth=200)
        second = self.lidar.get_scene(timeout=0)
        self.assertIsNot(first, second)
        self.assertEqual(first.depth_image[0], 100)
        self.assertEqual(second.depth_image[0], 200)
        self.assertIsInstance(first.depth_image, tuple)

    def test_last_row_does_not_complete_a_missing_row(self):
        self.lidar._process_packet(packet(7, 0), 1000)
        self.lidar._process_packet(packet(7, 55), 1001)
        for row in range(1, 55):
            if row != 24:
                self.lidar._process_packet(packet(7, row), 1002 + row)
        self.assertIsNone(self.lidar.get_scene(timeout=0))
        self.lidar._process_packet(packet(7, 24), 1100)
        self.assertEqual(self.lidar.get_scene(timeout=0).frame_id, 7)

    def test_latest_slot_and_frame_id_wrap(self):
        self.frame(254)
        self.frame(255)
        self.frame(0)
        self.assertEqual(self.lidar.get_scene(timeout=0).frame_id, 0)
        self.assertIsNone(self.lidar.get_scene(timeout=0))
        self.lidar._process_packet(packet(255, 0), 2000)
        self.assertIsNone(self.lidar.get_scene(timeout=0))

    def test_consumer_can_empty_latest_slot_between_full_and_eviction(self):
        class ConcurrentDrainQueue(queue.Queue):
            # 실제 경쟁 순서: 생산자 put이 Full을 판정한 직후 소비자가
            # 이전 Scene을 꺼냅니다. 다음 frame을 잃거나 parser를 죽이면 안 됩니다.
            def put_nowait(self, item):
                try:
                    return super().put_nowait(item)
                except queue.Full:
                    super().get_nowait()
                    raise

        self.lidar._shared_var_queue_data = ConcurrentDrainQueue(1)
        self.frame(7)
        self.frame(8)
        self.assertEqual(self.lidar.get_scene(timeout=0).frame_id, 8)
        self.assertEqual(self.lidar.error_count, 0)

    def test_incomplete_and_late_frames_are_not_mixed(self):
        for row in range(55):
            self.lidar._process_packet(packet(7, row, 100), row)
        self.frame(8, depth=200)
        self.lidar._process_packet(packet(7, 55, 100), 2000)
        scene = self.lidar.get_scene(timeout=0)
        self.assertEqual(scene.frame_id, 8)
        self.assertEqual(set(scene.depth_image), {200})
        self.assertGreaterEqual(self.lidar.counters['incomplete_frames'], 1)

    def test_malformed_packets_cannot_kill_parser_or_publish_scene(self):
        cases = [b'', b'BADHDR00' + bytes(24), packet(7, 56), packet(7, 0)[:-1],
                 packet(7, 0, flags=0x21)]
        for data in cases:
            self.lidar._process_packet(data, 1)
        self.assertIsNone(self.lidar.get_scene(timeout=0))
        self.assertEqual(self.lidar.counters['packet_errors'], 5)
        self.frame(8)
        self.assertEqual(self.lidar.get_scene(timeout=0).frame_id, 8)

    def test_duplicate_rows_cannot_replace_missing_rows(self):
        self.lidar._process_packet(packet(7, 0, 100), 1)
        self.lidar._process_packet(packet(7, 0, 200), 2)
        for row in range(1, 56):
            self.lidar._process_packet(packet(7, row, 100), 3 + row)
        scene = self.lidar.get_scene(timeout=0)
        self.assertEqual(set(scene.depth_image), {100})

    def test_packet_overflow_invalidates_partial_assembly(self):
        lidar = LidarML(packet_queue_size=1)
        self.addCleanup(lidar.disconnect)
        lidar._process_packet(packet(7, 0), 1)
        lidar._queue_packet(packet(7, 1), 2)
        lidar._queue_packet(packet(7, 2), 3)
        for row in range(1, 56):
            lidar._process_packet(packet(7, row), 4 + row)
        self.assertIsNone(lidar.get_scene(timeout=0))
        self.assertGreaterEqual(lidar.counters['packet_drops'], 1)

    def test_incomplete_frame_reports_error_and_rejects_older_completed_slot(self):
        self.frame(6)
        for row in range(55):
            self.lidar._process_packet(packet(7, row), 2000 + row)
        self.lidar._process_packet(packet(8, 0), 3000)
        self.assertGreater(self.lidar.error_count, 0)
        self.assertIsNone(self.lidar.get_scene(timeout=0))
        for row in range(1, 56):
            self.lidar._process_packet(packet(8, row), 3000 + row)
        scene = self.lidar.get_scene(timeout=0)
        self.assertEqual(scene.frame_id, 8)
        self.assertEqual(scene.error_generation, self.lidar.error_count)

    def test_packet_error_cannot_return_an_older_completed_slot(self):
        self.frame(7)
        self.lidar._process_packet(b'broken', 2000)
        self.assertIsNone(self.lidar.get_scene(timeout=0))
        self.frame(8)
        self.assertEqual(self.lidar.get_scene(timeout=0).frame_id, 8)

    def test_unexpected_parser_exception_stops_thread_and_reports_failure(self):
        # packet 형식 오류를 넘는 내부 예외를 주입합니다. thread가 조용히 죽지 않고
        # 서비스가 감지할 종료 상태와 오류를 남기는지 실제 thread로 확인합니다.
        self.lidar._thread_run.clear()
        self.lidar._queue_packet(None, 1)
        thread = threading.Thread(target=self.lidar._parser_thread_func)
        thread.start()
        thread.join(timeout=0.5)
        self.assertFalse(thread.is_alive())
        self.assertTrue(self.lidar._thread_run.is_set())
        self.assertGreater(self.lidar.error_count, 0)
        self.assertIn('parser thread terminated', self.lidar.last_error)


class SocketTests(unittest.TestCase):
    def test_partial_ack_and_stop_without_udp_are_bounded(self):
        sensor = FakeSensor()
        self.addCleanup(sensor.close)
        lidar = LidarML(timeout=0.15)
        self.addCleanup(lidar.disconnect)
        self.assertTrue(lidar.connect(*sensor.address))
        self.assertTrue(lidar.fps10(False))
        self.assertTrue(lidar.run())
        started = time.monotonic()
        self.assertTrue(lidar.stop())
        self.assertLess(time.monotonic() - started, 0.8)
        self.assertFalse(lidar.threads_alive())

    def test_false_ack_is_not_overridden_by_true_in_another_field(self):
        sensor = FakeSensor({'json_ack': False, 'note': 'true is not the ACK'})
        self.addCleanup(sensor.close)
        lidar = LidarML(timeout=0.15)
        self.addCleanup(lidar.disconnect)
        self.assertTrue(lidar.connect(*sensor.address))
        self.assertFalse(lidar.depth_enable(True))

    def test_control_request_timeout_does_not_block_forever(self):
        sensor = FakeSensor({'unrelated': 'data'})
        self.addCleanup(sensor.close)
        lidar = LidarML(timeout=0.15)
        self.addCleanup(lidar.disconnect)
        self.assertTrue(lidar.connect(*sensor.address))
        started = time.monotonic()
        self.assertFalse(lidar.intensity_enable(True))
        self.assertLess(time.monotonic() - started, 0.7)


if __name__ == '__main__':
    unittest.main()
