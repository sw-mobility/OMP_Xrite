# SPDX-License-Identifier: LGPL-3.0-only
# See LICENSE.SOSLAB and COPYING.GPL3 in this directory.
# Modified on 2026-10-28 for single-echo depth and intensity reception,
# frame assembly, socket waits and reconnection handling.
"""SOSLAB ML-X Python SDK v2.3.2의 Depth/Intensity 수신용 보완 사본.

원본: SOSLAB-github/ML-X_SDK, revision eb28ced7f3ec763872c56372f1e07c38f68ab60a
경로: MLX_API/pylibsoslab/libsoslab_ml.py

공식 TCP 명령·UDP packet 구조·LidarML API를 유지합니다. 이 서비스에서는
Single Echo의 Depth/Intensity만 필요하므로 Ambient/Point Cloud는 변환하지 않습니다.
frame 조립과 socket 대기를 명시적으로 검증하며 원본은 build 입력에 별도 보존합니다.
"""
import json
import math
import queue
import socket
import struct
import threading
import time


class Point:
    """원본 SDK의 공개 타입을 유지합니다. 이 서비스는 Point Cloud를 만들지 않습니다."""
    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z


class Scene:
    """조립 중에는 list, 소비자에게 넘기는 완료 snapshot에는 tuple을 사용합니다."""
    def __init__(self):
        self.rows, self.cols = 56, 192
        self.timestamp, self.timestamp_raw = [], []
        self.depth_image, self.intensity_image = [], []
        self.ambient_image, self.pointcloud = [], []
        self.frame_id, self.status = 0, 0
        self.frame_received_monotonic_ns = 0
        self.frame_complete_monotonic_ns = 0
        self.frame_integrity = 'SDK_UNVERIFIED'
        self.error_generation = 0

    def initialize(self, depth_completion):
        self.cols = 576 if depth_completion else 192
        self.timestamp = [0.0] * self.rows
        self.timestamp_raw = [0] * self.rows
        self.depth_image = [0] * (self.rows * self.cols)
        self.intensity_image = [0] * (self.rows * self.cols)


class LidarML:
    """TCP 제어, UDP 수신, frame parser의 수명과 제한된 queue를 관리합니다."""
    def __init__(self, timeout=1.0, packet_queue_size=128):
        if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                or not math.isfinite(timeout) or not 0 < timeout <= 10):
            raise ValueError('timeout must be in (0, 10] seconds')
        if type(packet_queue_size) is not int or not 1 <= packet_queue_size <= 1024:
            raise ValueError('packet_queue_size must be in [1, 1024]')
        self.timeout = float(timeout)
        self._packet_queue_size = packet_queue_size
        self._tcp_socket = self._udp_socket = None
        self._udp_thread = self._parser_thread = None
        self._thread_run = threading.Event()  # set이면 종료 요청입니다.
        self._thread_run.set()
        self._tcp_lock = threading.Lock()
        self._connected = self._running = False
        self._ml_ip, self._ml_port = '192.168.1.10', 2000
        self._shared_var_port, self._local_ip = 0, None
        self._shared_var_queue_packet = queue.Queue(packet_queue_size)
        self._shared_var_queue_data = queue.Queue(1)
        self._ack_buffer = ''
        self._scene = None
        self._seen_rows = set()
        self._last_completed_id = None
        self._overflow_epoch = self._assembly_epoch = 0
        self.last_error = ''
        self.error_count = 0
        self.counters = dict(packet_errors=0, packet_drops=0, frame_drops=0,
                             incomplete_frames=0, duplicate_rows=0, late_packets=0,
                             frames=0, invalid_timestamps=0)

    def api_info(self):
        return 'SOSLAB LiDAR ML-X API v2.3.2 / bounded Python receiver'

    def _error(self, message):
        # 예외를 print만 하고 숨기지 않습니다. 서비스가 count의 변화를 감지하여
        # 과거 inference를 무효화하고 last_error를 자신의 순환 로그에 기록합니다.
        self.last_error = str(message)
        self.error_count += 1

    def is_connected(self):
        if not self._connected or self._tcp_socket is None:
            return False
        try:
            self._tcp_socket.getpeername()
            return True
        except OSError:
            return False

    def connect(self, ml_ip='192.168.1.10', ml_port=2000, local_ip=None):
        """명시된 NIC 주소에서 TCP를 연결하고 UDP가 사용할 local port를 얻습니다."""
        self.disconnect()
        self._ml_ip, self._ml_port, self._local_ip = ml_ip, ml_port, local_ip
        self._tcp_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._tcp_socket.settimeout(self.timeout)
        try:
            if local_ip is not None:
                self._tcp_socket.bind((local_ip, 0))
            self._tcp_socket.connect((ml_ip, ml_port))
            self._local_ip, self._shared_var_port = self._tcp_socket.getsockname()
            self._connected = True
            self._ack_buffer = ''
            return True
        except OSError as error:
            self._error('TCP connect: ' + str(error))
            self._tcp_socket.close()
            self._tcp_socket = None
            return False

    def _tcp_thread_func(self, msg=None, send_type=None, warning_print=0):
        """원본의 명령 문자열을 사용하되 분할된 ACK와 false 값을 정확히 처리합니다."""
        if not self.is_connected():
            self._error('TCP control requested without a connected peer')
            return False
        payload = {'command': msg} if send_type == 0 else {'PL_Reg': json.loads('{' + msg + '}')}
        deadline = time.monotonic() + self.timeout
        with self._tcp_lock:
            try:
                self._tcp_socket.settimeout(self.timeout)
                self._tcp_socket.sendall(json.dumps(payload).encode())
                while True:
                    # ACK는 TCP recv 경계와 일치하지 않습니다. 완성된 JSON 하나씩
                    # 꺼내며 나머지는 다음 응답을 위해 보존합니다. NUL 구분도 허용합니다.
                    self._ack_buffer = self._ack_buffer.lstrip('\x00\r\n ')
                    try:
                        response, end = json.JSONDecoder().raw_decode(self._ack_buffer)
                    except json.JSONDecodeError:
                        response, end = None, 0
                    if end:
                        self._ack_buffer = self._ack_buffer[end:]
                        if isinstance(response, dict) and type(response.get('json_ack')) is bool:
                            if not response['json_ack']:
                                self._error('sensor rejected control command')
                            return response['json_ack']
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError('control ACK deadline exceeded')
                    self._tcp_socket.settimeout(remaining)
                    chunk = self._tcp_socket.recv(4096)
                    if not chunk:
                        raise ConnectionError('sensor closed control connection')
                    self._ack_buffer += chunk.decode('utf-8')
                    if len(self._ack_buffer) > 65536:
                        raise ValueError('control ACK exceeds 64 KiB')
            except (OSError, ValueError, UnicodeError) as error:
                self._connected = False
                self._error('TCP control: ' + str(error))
                return False

    def fps10(self, enable):
        return self._tcp_thread_func('"frame_interval":10' if enable else '"frame_interval":20', 1)

    def depth_completion(self, enable):
        return self._tcp_thread_func('"depth_complt_en":1' if enable else '"depth_complt_en":0', 1)

    def ambient_enable(self, enable):
        return self._tcp_thread_func('"packet_ambient_en":1' if enable else '"packet_ambient_en":0', 1)

    def depth_enable(self, enable):
        return self._tcp_thread_func('"packet_depth_en":1' if enable else '"packet_depth_en":0', 1)

    def intensity_enable(self, enable):
        return self._tcp_thread_func('"packet_intensity_en":1' if enable else '"packet_intensity_en":0', 1)

    def multi_echo_enable(self, enable):
        # 원본 C++ SDK의 동일 revision에서 확인한 공식 PL_Reg 명령입니다.
        return self._tcp_thread_func('"packet_multi_echo_en":1' if enable else '"packet_multi_echo_en":0', 1)

    def sync_mode_slave_enable(self, enable):
        return self._tcp_thread_func('"sync_mode":1' if enable else '"sync_mode":0', 1)

    def run(self):
        if self.threads_alive() or not self.is_connected():
            self._error('run requires a connected, stopped receiver')
            return False
        self._shared_var_queue_packet = queue.Queue(self._packet_queue_size)
        self._shared_var_queue_data = queue.Queue(1)
        self._scene, self._seen_rows, self._last_completed_id = None, set(), None
        self._overflow_epoch = self._assembly_epoch = 0
        try:
            self._udp_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._udp_socket.settimeout(min(self.timeout, 0.1))
            # sensor run 전에 bind하여 첫 frame의 앞부분을 놓치지 않습니다.
            self._udp_socket.bind((self._local_ip, self._shared_var_port))
        except OSError as error:
            self._error('UDP bind: ' + str(error))
            self._stop_threads()
            return False
        self._thread_run.clear()
        self._parser_thread = threading.Thread(target=self._parser_thread_func, name='mlx-parser', daemon=True)
        self._udp_thread = threading.Thread(target=self._udp_thread_func, name='mlx-udp', daemon=True)
        self._parser_thread.start()
        self._udp_thread.start()
        self._running = self._tcp_thread_func('run', 0)
        if not self._running:
            self._stop_threads()
        return self._running

    def threads_alive(self):
        return any(t is not None and t.is_alive() for t in (self._udp_thread, self._parser_thread))

    def _stop_threads(self):
        self._thread_run.set()
        if self._udp_socket is not None:
            self._udp_socket.close()
        deadline = time.monotonic() + 1.0
        for thread in (self._udp_thread, self._parser_thread):
            if thread is not None and thread is not threading.current_thread():
                thread.join(max(0, deadline - time.monotonic()))
        if self.threads_alive():
            self._error('receiver threads did not stop before deadline')
            return False
        self._udp_thread = self._parser_thread = self._udp_socket = None
        self._running = False
        return True

    def stop(self):
        # 무응답 UDP 때문에 stop 명령까지 영원히 도달하지 못하던 원본 동작을 수정합니다.
        stopped = self._stop_threads()
        acknowledged = self._tcp_thread_func('stop', 0) if self.is_connected() else True
        return stopped and acknowledged

    def disconnect(self):
        stopped = self._stop_threads()
        if self._tcp_socket is not None:
            self._tcp_socket.close()
        self._tcp_socket = None
        self._connected = False
        return stopped

    def _queue_packet(self, data, received_ns):
        try:
            self._shared_var_queue_packet.put_nowait((data, received_ns))
        except queue.Full:
            # UDP 수신 thread는 parser state를 직접 수정하지 않습니다. epoch만
            # 올리고 오래된 packet을 버린 뒤 parser가 자신의 frame을 폐기하게 합니다.
            self._overflow_epoch += 1
            self.counters['packet_drops'] += 1
            self._error('packet queue overflow; partial frame invalidated')
            while True:
                try:
                    self._shared_var_queue_packet.get_nowait()
                except queue.Empty:
                    break
            self._shared_var_queue_packet.put_nowait((data, received_ns))

    def _udp_thread_func(self):
        while not self._thread_run.is_set():
            try:
                data, peer = self._udp_socket.recvfrom(65532)
                received_ns = time.monotonic_ns()
                if peer[0] == self._ml_ip:
                    self._queue_packet(data, received_ns)
            except socket.timeout:
                continue
            except OSError as error:
                if not self._thread_run.is_set():
                    self._error('UDP receive: ' + str(error))
                break

    def _parser_thread_func(self):
        try:
            while not self._thread_run.is_set():
                try:
                    data, received_ns = self._shared_var_queue_packet.get(timeout=0.1)
                except queue.Empty:
                    continue
                self._process_packet(data, received_ns)
        except Exception as error:
            # 예상하지 못한 parser 오류도 서비스가 검출할 수 있게 남깁니다.
            self._error('parser thread terminated: ' + repr(error))
            self._thread_run.set()

    def _discard_frame(self):
        if self._seen_rows:
            self.counters['incomplete_frames'] += 1
            self._error('incomplete frame discarded')
        self._scene, self._seen_rows = None, set()

    def _process_packet(self, packet_data, received_ns):
        """원본 parser의 한 packet 처리를 분리하여 손상·누락을 단위 시험합니다.

        header는 32 byte입니다: 0..7 signature, 8..15 timestamp,
        16..23 sensing status, 24 type flags, 25 frame ID, 26 row.
        픽셀은 Depth4 + Intensity2 + reserved2 + PointCloud8 byte입니다.
        """
        try:
            if self._assembly_epoch != self._overflow_epoch:
                self._discard_frame()
                self._assembly_epoch = self._overflow_epoch
            if len(packet_data) < 32:
                raise ValueError('packet shorter than header')
            header, raw_time, status, flags, frame_id, row = struct.unpack_from('<8sQQBBB5x', packet_data)
            if header != b'LIDARPKT' or row >= 56:
                raise ValueError('invalid signature or row')
            if flags & 0x0f or flags & 0xc0:
                raise ValueError('only single echo with depth and intensity enabled is supported')
            cols = 576 if flags & 0x10 else 192
            offset = 32 + (0 if flags & 0x20 else 576 * 4)
            if len(packet_data) != offset + cols * 16:
                raise ValueError('packet length does not match mode')
            if self._scene is not None and frame_id != self._scene.frame_id:
                delta = (frame_id - self._scene.frame_id) & 0xff
                if delta >= 128:
                    self.counters['late_packets'] += 1
                    return
                self._discard_frame()
            if self._scene is None:
                if row != 0:
                    return
                if self._last_completed_id is not None:
                    delta = (frame_id - self._last_completed_id) & 0xff
                    if delta == 0 or delta >= 128:
                        self.counters['late_packets'] += 1
                        return
                self._scene = Scene()
                self._scene.initialize(bool(flags & 0x10))
                self._scene.frame_id = frame_id
                self._scene.error_generation = self.error_count
                self._frame_flags = flags
            if flags != self._frame_flags:
                raise ValueError('packet mode changed within a frame')
            if row in self._seen_rows:
                self.counters['duplicate_rows'] += 1
                return
            # strided unpack는 원본과 같은 pixel offset을 사용합니다. 이번 서비스가
            # 쓰지 않는 Point Cloud 8 byte는 변환하지 않고 건너뜁니다.
            values = tuple(struct.iter_unpack('<IH2x8x', memoryview(packet_data)[offset:]))
            start = row * cols
            self._scene.depth_image[start:start + cols] = [v[0] for v in values]
            self._scene.intensity_image[start:start + cols] = [v[1] for v in values]
            self._scene.timestamp_raw[row] = raw_time
            nsec = raw_time & 0xffffffff
            if nsec >= 1_000_000_000:
                self.counters['invalid_timestamps'] += 1
            self._scene.timestamp[row] = (raw_time >> 32) + nsec / 1e9
            self._scene.status |= status
            self._scene.frame_received_monotonic_ns = max(self._scene.frame_received_monotonic_ns, received_ns)
            self._seen_rows.add(row)
            if len(self._seen_rows) != 56:
                return
            # 배열을 tuple로 확정한 뒤 생산자 참조를 버립니다. 소비자가 읽는 동안
            # 다음 frame의 parser가 같은 Scene을 수정할 수 없습니다.
            scene = self._scene
            scene.depth_image = tuple(scene.depth_image)
            scene.intensity_image = tuple(scene.intensity_image)
            scene.timestamp = tuple(scene.timestamp)
            scene.timestamp_raw = tuple(scene.timestamp_raw)
            scene.frame_complete_monotonic_ns = time.monotonic_ns()
            scene.frame_integrity = 'VERIFIED'
            self._last_completed_id = scene.frame_id
            self._scene, self._seen_rows = None, set()
            self.counters['frames'] += 1
            try:
                self._shared_var_queue_data.put_nowait(scene)
            except queue.Full:
                try:
                    self._shared_var_queue_data.get_nowait()
                    self.counters['frame_drops'] += 1
                except queue.Empty:
                    # Full 판정 직후 소비자가 이전 Scene을 꺼낼 수 있습니다.
                    # 생산자는 하나뿐이므로 비어 있는 슬롯에 새 Scene을 넣으면 됩니다.
                    pass
                self._shared_var_queue_data.put_nowait(scene)
        except (ValueError, struct.error, OverflowError) as error:
            self.counters['packet_errors'] += 1
            self._error('invalid LiDAR packet: ' + str(error))
            self._discard_frame()

    def get_scene(self, timeout=0.1):
        """최신 완료 frame 하나를 꺼냅니다. 새 frame이 없으면 제한 시간 후 None입니다."""
        try:
            scene = self._shared_var_queue_data.get(timeout=timeout)
            # 오류 이전에 완료되어 queue에서 대기하던 frame은 복구 근거가 아닙니다.
            # 새 오류 세대에서 처음부터 조립한 frame만 소비자에게 전달합니다.
            return scene if scene.error_generation == self.error_count else None
        except queue.Empty:
            return None
