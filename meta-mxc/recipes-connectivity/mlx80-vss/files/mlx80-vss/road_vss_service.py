#!/usr/bin/env python3
"""ML-X80의 단일 ROI에서 노면 상태와 평균 거리를 제공하는 Python 서비스.

실행 흐름은 아래 순서입니다.
1. 설정과 보정 근거를 검사합니다. 보정이 없으면 UNKNOWN이 정상 출력입니다.
2. SDK worker가 센서를 연결하고 최신 ROI 통계 하나를 저장합니다.
3. asyncio timer가 센서 수신과 독립적으로 50ms deadline을 유지합니다.
4. sender는 최신 상태를 확인하고 노면 상태와 평균 거리를 함께 발행합니다.

설정, 상태, lifecycle, Publisher를 이 파일에서 읽을 수 있게 유지합니다.
기하·통계만 roi_stats.py에, 제조사 packet 처리는 vendor SDK에 둡니다.
"""
import argparse
import asyncio
from collections import deque
import copy
import ipaddress
import json
import logging
from logging.handlers import RotatingFileHandler
import math
from pathlib import Path
import random
import resource
import signal
import sys
import threading
import time

from roi_stats import compute_stats, roi_indices, validate_roi
from vendor.libsoslab_ml import LidarML

SIGNAL_PATH = 'Vehicle.Exterior.RoadSurfaceCondition'
DISTANCE_SIGNAL_PATH = 'Vehicle.Exterior.Lidar.ROI.MeanDistance'
LOGGER = logging.getLogger('mlx80-vss')
FRAME_LOG = logging.getLogger('mlx80-frames')


def _finite_number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def validate_calibration(calibration):
    """사용자가 실측·검증한 보정만 허용합니다. 기본 threshold는 만들지 않습니다."""
    if not isinstance(calibration, dict):
        raise ValueError('calibration must be an object')
    if calibration.get('validated') is not True or calibration.get('road_roi_confirmed') is not True:
        raise ValueError('calibration and road ROI must be explicitly validated')
    if not isinstance(calibration.get('evidence'), str) or not calibration['evidence'].strip():
        raise ValueError('calibration evidence is required')
    names = ('threshold', 'deadband', 'intensity_min', 'intensity_max',
             'depth_min_raw', 'depth_max_raw', 'min_valid_ratio')
    if any(not _finite_number(calibration.get(name)) for name in names):
        raise ValueError('calibration domain values must be finite numbers')
    if (calibration['dry_when'] not in ('above', 'below') or calibration['deadband'] < 0
            or not 0 <= calibration['intensity_min'] <= calibration['threshold'] <= calibration['intensity_max'] <= 65535
            or not 0 < calibration['depth_min_raw'] <= calibration['depth_max_raw'] <= 262143
            or not 0 <= calibration['min_valid_ratio'] <= 1):
        raise ValueError('invalid calibration domain or direction')
    return calibration


def classify(stats, calibration):
    """1=DRY, 2=WET, 나머지 조건은 모두 0=UNKNOWN으로 반환합니다.

    이 함수에 포함된 숫자는 VSS enum 코드뿐입니다. 반사 강도와 Dry/Wet의 관계는
    보정 파일에서만 읽고, threshold 양쪽의 deadband는 판정을 유보합니다.
    """
    if not calibration or stats.get('status') != 'VALID' or stats.get('frame_integrity') != 'VERIFIED':
        return 0
    try:
        validate_calibration(calibration)
    except (ValueError, KeyError, TypeError):
        return 0
    intensity, depth, ratio = (stats.get(k) for k in ('mean_intensity', 'median_depth_raw', 'valid_ratio'))
    if not all(_finite_number(v) for v in (intensity, depth, ratio)):
        return 0
    if not (calibration['intensity_min'] <= intensity <= calibration['intensity_max']
            and calibration['depth_min_raw'] <= depth <= calibration['depth_max_raw']
            and calibration['min_valid_ratio'] <= ratio <= 1):
        return 0
    delta = intensity - calibration['threshold']
    if abs(delta) <= calibration['deadband']:
        return 0
    dry = (delta > 0) == (calibration['dry_when'] == 'above')
    return 1 if dry else 2


def load_config(path):
    """64KiB 이하의 JSON 설정을 읽고 실행에 필요한 범위를 검사합니다."""
    path = Path(path)
    data = path.read_bytes()
    if len(data) > 65536:
        raise ValueError('configuration exceeds 64 KiB')
    cfg = json.loads(data)
    if not isinstance(cfg, dict):
        raise ValueError('configuration must be an object')
    cfg = copy.deepcopy(cfg)
    if not isinstance(cfg.get('roi'), dict) or not isinstance(cfg.get('lidar', {}), dict):
        raise ValueError('roi and lidar must be objects')
    corners = cfg.get('roi', {}).get('corners')
    # 실제 영상 bounds는 frame을 받은 뒤 다시 검사합니다. 여기서는 uint16
    # 영상 좌표의 표현 범위와 네 점의 형태·교차·면적부터 확인합니다.
    validate_roi(corners, 65536, 65536)
    cfg.setdefault('publish_period_ms', 50)
    cfg.setdefault('stale_timeout_ms', 250)
    cfg.setdefault('rpc_timeout_ms', 40)
    cfg.setdefault('min_valid_count', 1)
    cfg.setdefault('min_valid_ratio', 0.0)
    cfg.setdefault('broker_endpoint', '127.0.0.1:55556')
    if type(cfg['publish_period_ms']) is not int or cfg['publish_period_ms'] != 50:
        raise ValueError('publish_period_ms must be exactly 50')
    if type(cfg['stale_timeout_ms']) is not int or not 1 <= cfg['stale_timeout_ms'] <= 60000:
        raise ValueError('stale_timeout_ms must be in [1, 60000]')
    if type(cfg['rpc_timeout_ms']) is not int or not 1 <= cfg['rpc_timeout_ms'] <= 50:
        raise ValueError('rpc_timeout_ms must be in [1, 50]')
    if type(cfg['min_valid_count']) is not int or cfg['min_valid_count'] < 1:
        raise ValueError('min_valid_count must be positive')
    if not _finite_number(cfg['min_valid_ratio']) or not 0 <= cfg['min_valid_ratio'] <= 1:
        raise ValueError('min_valid_ratio must be in [0, 1]')
    if not isinstance(cfg['broker_endpoint'], str) or not cfg['broker_endpoint']:
        raise ValueError('broker_endpoint is required')
    lidar = cfg.setdefault('lidar', {})
    lidar.setdefault('device_ip', '192.168.1.10')
    lidar.setdefault('local_ip', '192.168.1.15')
    lidar.setdefault('port', 2000)
    lidar.setdefault('control_timeout_s', 2.0)
    for key in ('device_ip', 'local_ip'):
        if ipaddress.ip_address(lidar[key]).version != 4:
            raise ValueError('LiDAR addresses must be IPv4')
    if type(lidar['port']) is not int or not 1 <= lidar['port'] <= 65535:
        raise ValueError('invalid LiDAR port')
    if not _finite_number(lidar['control_timeout_s']) or not 0 < lidar['control_timeout_s'] <= 10:
        raise ValueError('control_timeout_s must be in (0, 10]')
    cfg['calibration'], cfg['calibration_error'] = None, ''
    if cfg.get('calibration_file'):
        try:
            cal_path = path.parent / cfg['calibration_file']
            cal_data = cal_path.read_bytes()
            if len(cal_data) > 65536:
                raise ValueError('calibration exceeds 64 KiB')
            cfg['calibration'] = validate_calibration(json.loads(cal_data))
        except (OSError, ValueError, KeyError, TypeError) as error:
            # 보정 파일 오류는 live transport를 중단할 이유가 아닙니다.
            # 진단은 계속하되 실제 판정값을 UNKNOWN으로 제한합니다.
            cfg['calibration_error'] = str(error)
    return cfg


class LatestState:
    """SDK worker와 Publisher가 공유하는 작은 상태입니다. I/O는 lock 밖에서 합니다."""
    def __init__(self, config):
        self.lock = threading.Lock()
        self.config = copy.deepcopy(config)
        self.revision = 1
        self.current = None
        self.shape = None
        self.reason = 'NO_FRAME'
        self.frames = 0
        self.reconnects = 0
        self.sdk_counters = {}

    def roi_snapshot(self):
        with self.lock:
            return copy.deepcopy(self.config), self.revision

    def update(self, record, revision):
        with self.lock:
            if revision != self.revision:
                return False
            received = record.get('frame_received_monotonic_ns')
            if type(received) is not int or received < 0:
                self.current, self.reason = None, 'INVALID_TIME'
                return False
            if self.current and received < self.current['frame_received_monotonic_ns']:
                return False
            self.current = dict(record)
            self.shape = record['rows'], record['cols']
            self.frames += 1
            self.reason = record['status']
            return True

    def invalidate(self, reason):
        with self.lock:
            self.current, self.reason = None, reason

    def reload(self, config):
        with self.lock:
            rows, cols = self.shape or (65536, 65536)
            validate_roi(config['roi']['corners'], rows, cols)
            # 운용 중 재연결 대상이나 주기가 조용히 바뀌지 않게 합니다.
            # SIGHUP은 ROI·보정·freshness 갱신용이며 주소/주기 변경은 재실행합니다.
            for name in ('lidar', 'broker_endpoint', 'publish_period_ms', 'rpc_timeout_ms'):
                if config.get(name) != self.config.get(name):
                    raise ValueError(name + ' change requires a service restart')
            self.config = copy.deepcopy(config)
            self.revision += 1
            self.current, self.reason = None, 'ROI_CHANGED'

    def read(self, now_ns):
        with self.lock:
            sample = dict(self.current) if self.current else None
            cfg, reason, revision = self.config, self.reason, self.revision
            age_ns = now_ns - sample['frame_received_monotonic_ns'] if sample else None
            distance_m = None
            if sample is None:
                value = 0
            elif age_ns < 0:
                value, reason = 0, 'INVALID_TIME'
            elif age_ns >= cfg['stale_timeout_ms'] * 1_000_000:
                value, reason = 0, 'STALE'
            elif sample['status'] != 'VALID':
                value, reason = 0, sample['status']
            elif sample.get('frame_integrity') != 'VERIFIED':
                value, reason = 0, 'UNVERIFIED_FRAME'
            else:
                distance = sample.get('mean_distance_m')
                if _finite_number(distance) and 0 < distance <= 262.143:
                    distance_m = float(distance)
                value = classify(sample, cfg.get('calibration'))
                reason = 'CLASSIFIED' if value else ('NO_CALIBRATION' if not cfg.get('calibration') else 'UNCLASSIFIED')
            return dict(value=value, distance_m=distance_m, reason=reason, roi_revision=revision,
                        frame_age_ms=age_ns / 1e6 if age_ns is not None else None, stats=sample)


def next_deadline_ns(deadline_ns, now_ns, period_ns):
    """과거 tick은 건너뛰고 최초 기준 시각에 정렬된 다음 deadline을 반환합니다."""
    skipped = max(0, (now_ns - deadline_ns) // period_ns)
    return deadline_ns + (skipped + 1) * period_ns, skipped


async def publish_snapshot(stub, snapshot, rpc_timeout_s):
    """Publish condition and distance from one snapshot; clear unavailable distance."""
    from kuksa.val.v2 import types_pb2 as types, val_pb2 as val

    condition = types.Datapoint(value=types.Value(uint32=snapshot['value']))
    condition.timestamp.GetCurrentTime()
    distance = types.Datapoint()
    distance.timestamp.CopyFrom(condition.timestamp)
    if snapshot['distance_m'] is not None:
        distance.value.double = snapshot['distance_m']
    # An absent value maps to KUKSA NotAvailable, rather than a false zero range.
    requests = (
        val.PublishValueRequest(signal_id=types.SignalID(path=SIGNAL_PATH), data_point=condition),
        val.PublishValueRequest(signal_id=types.SignalID(path=DISTANCE_SIGNAL_PATH), data_point=distance),
    )
    results = await asyncio.gather(*(stub.PublishValue(request, timeout=rpc_timeout_s)
                                     for request in requests), return_exceptions=True)
    errors = {request.signal_id.path: result for request, result in zip(requests, results)
              if isinstance(result, BaseException)}
    if len(errors) == len(requests):
        raise next(iter(errors.values()))
    return errors


async def publish_loop(state, send_value, stop, metrics, rpc_timeout_s=0.04):
    """50ms timer와 한 개 sender를 분리하여 RPC 지연이 tick을 멈추지 않게 합니다."""
    for name in ('ticks', 'attempts', 'successes', 'failures', 'missed_ticks',
                 'replaced_pending', 'suppressed', 'unknown_ticks'):
        metrics.setdefault(name, 0)
    metrics.setdefault('jitter_ns', deque(maxlen=12000))
    metrics.setdefault('state_reasons', {})
    pending = asyncio.Queue(maxsize=1)

    async def sender():
        backoff, reconnect_at = 0.1, 0.0
        while True:
            await pending.get()
            if time.monotonic() < reconnect_at:
                metrics['suppressed'] += 1
                continue
            # token만 queue에 둡니다. RPC 직전에 다시 읽어 대기 중 만료된
            # DRY/WET이나 과거 ROI 값이 뒤늦게 발행되는 것을 막습니다.
            current = state.read(time.monotonic_ns())
            metrics['attempts'] += 1
            try:
                errors = await asyncio.wait_for(send_value(current), timeout=rpc_timeout_s)
                if errors:
                    metrics['failures'] += 1
                    for path, error in errors.items():
                        LOGGER.warning('PublishValue failed for %s: %s', path, error)
                else:
                    metrics['successes'] += 1
                # A rejected extension must not delay the healthy condition signal.
                backoff, reconnect_at = 0.1, 0.0
            except Exception as error:
                metrics['failures'] += 1
                LOGGER.warning('PublishValue failed: %s', error)
                reconnect_at = time.monotonic() + min(2.0, backoff * random.uniform(0.8, 1.2))
                backoff = min(2.0, backoff * 2)

    worker = asyncio.create_task(sender())
    period_ns = 50_000_000
    deadline = time.monotonic_ns() + period_ns
    try:
        while not stop.is_set():
            delay = max(0, deadline - time.monotonic_ns()) / 1e9
            try:
                await asyncio.wait_for(stop.wait(), timeout=delay)
                break
            except asyncio.TimeoutError:
                pass
            now = time.monotonic_ns()
            metrics['ticks'] += 1
            metrics['jitter_ns'].append(max(0, now - deadline))
            deadline, missed = next_deadline_ns(deadline, now, period_ns)
            metrics['missed_ticks'] += missed
            current = state.read(now)
            reasons = metrics['state_reasons']
            reasons[current['reason']] = reasons.get(current['reason'], 0) + 1
            if current['value'] == 0:
                metrics['unknown_ticks'] += 1
            if pending.full():
                pending.get_nowait()
                metrics['replaced_pending'] += 1
            pending.put_nowait(None)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


def sdk_worker(state, stop):
    """센서의 느린 제어 요청과 통계를 담당합니다. Publisher와 lock을 오래 공유하지 않습니다."""
    backoff = 0.1
    while not stop.is_set():
        cfg, _ = state.roi_snapshot()
        sensor = cfg['lidar']
        lidar = LidarML(timeout=sensor['control_timeout_s'])
        try:
            if not lidar.connect(sensor['device_ip'], sensor['port'], sensor['local_ip']):
                raise ConnectionError(lidar.last_error)
            # 이전 프로세스가 run 뒤 비정상 종료했어도 센서는 계속 송신할 수 있습니다.
            # 실제 장비는 streaming 중 PL_Reg 변경을 거부하므로 먼저 stop ACK로
            # idle 상태를 확정한 뒤 FPS·출력 모드를 설정합니다.
            if not lidar.stop():
                raise ConnectionError('initial stop: ' + lidar.last_error)
            settings = [('fps10', False), ('depth_completion', False), ('ambient_enable', False),
                        ('multi_echo_enable', False), ('depth_enable', True), ('intensity_enable', True)]
            for name, value in settings:
                if stop.is_set():
                    return
                if not getattr(lidar, name)(value):
                    raise ConnectionError(name + ': ' + lidar.last_error)
            if not lidar.run():
                raise ConnectionError('run: ' + lidar.last_error)
            LOGGER.info('LiDAR streaming started at %s:%s', sensor['device_ip'], sensor['port'])
            last_frame = time.monotonic()
            seen_errors = lidar.error_count
            cached_key, indices = None, ()
            while not stop.is_set():
                if lidar.error_count != seen_errors:
                    seen_errors = lidar.error_count
                    state.invalidate('SDK_ERROR')
                    LOGGER.warning('SDK: %s', lidar.last_error)
                scene = lidar.get_scene(timeout=0.1)
                if scene is None:
                    if not lidar.threads_alive() or time.monotonic() - last_frame > 2.0:
                        raise TimeoutError('no complete LiDAR frame for two seconds')
                    continue
                last_frame = time.monotonic()
                cfg, revision = state.roi_snapshot()
                started = time.monotonic_ns()
                key = (revision, scene.rows, scene.cols)
                try:
                    if key != cached_key:
                        indices = roi_indices(cfg['roi']['corners'], scene.rows, scene.cols)
                        cached_key = key
                    stats = compute_stats(scene, indices, cfg['min_valid_count'], cfg['min_valid_ratio'])
                except ValueError as error:
                    state.invalidate('INVALID_ROI_OR_SCENE')
                    LOGGER.error('ROI rejected: %s', error)
                    continue
                stats.update(rows=scene.rows, cols=scene.cols, frame_id=scene.frame_id,
                             frame_integrity=scene.frame_integrity, status_word=scene.status,
                             frame_received_monotonic_ns=scene.frame_received_monotonic_ns,
                             frame_complete_monotonic_ns=scene.frame_complete_monotonic_ns,
                             roi_compute_us=(time.monotonic_ns() - started) / 1000,
                             roi_revision=revision)
                # get_scene 뒤 통계 계산 중 새 수신 오류가 발생해도 과거 snapshot으로
                # UNKNOWN을 복구하지 않습니다. 오류 감지는 다음 worker 반복에서도 수행합니다.
                if scene.error_generation != lidar.error_count:
                    state.invalidate('SDK_ERROR')
                    continue
                if state.update(stats, revision):
                    FRAME_LOG.info(json.dumps(stats, ensure_ascii=False, allow_nan=False))
                with state.lock:
                    state.sdk_counters = dict(lidar.counters)
                backoff = 0.1
        except (OSError, ValueError, RuntimeError) as error:
            state.invalidate('SENSOR_DISCONNECTED')
            LOGGER.warning('LiDAR connection/reception failed: %s', error)
            with state.lock:
                state.reconnects += 1
        finally:
            lidar.stop()
            if not lidar.disconnect():
                LOGGER.critical('SDK threads did not terminate; automatic reuse stopped')
                return
        stop.wait(backoff)
        backoff = min(2.0, backoff * 2)


def metrics_summary(state, metrics, started, cpu_started):
    """예정 tick과 RPC 수용 결과를 구분합니다. 별도 readback 성공을 추정하지 않습니다."""
    jitters = sorted(metrics.get('jitter_ns', ()))
    elapsed = max(time.monotonic() - started, 1e-9)
    result = {k: v for k, v in metrics.items() if k != 'jitter_ns'}
    result.update(elapsed_s=elapsed, cpu_percent_one_core=(time.process_time() - cpu_started) / elapsed * 100,
                  max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    if jitters:
        result['tick_jitter_ms'] = dict(min=jitters[0] / 1e6, mean=sum(jitters) / len(jitters) / 1e6,
                                      p99=jitters[max(0, math.ceil(len(jitters) * 0.99) - 1)] / 1e6,
                                      max=jitters[-1] / 1e6,
                                      over_10ms=sum(j > 10_000_000 for j in jitters))
    with state.lock:
        result.update(frames=state.frames, reconnects=state.reconnects, sdk_counters=dict(state.sdk_counters))
    result['latest'] = state.read(time.monotonic_ns())
    return result


async def run_service(args, cfg):
    # gRPC는 CLI help나 계산 단위 시험에 필요하지 않으므로 실행 시점에만 import합니다.
    # 생성 코드는 같은 revision의 proto를 사용하고 application 내부 모델과 분리합니다.
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'generated'))
    import grpc
    from kuksa.val.v2 import val_pb2_grpc

    state, stop, sdk_stop = LatestState(cfg), asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    for name in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(name, stop.set)

    def reload_roi():
        try:
            state.reload(load_config(args.config))
            LOGGER.info('ROI/calibration reloaded: revision=%s', state.revision)
        except (OSError, ValueError, KeyError, TypeError) as error:
            LOGGER.error('Reload rejected; previous valid ROI retained: %s', error)

    loop.add_signal_handler(signal.SIGHUP, reload_roi)
    channel = grpc.aio.insecure_channel(cfg['broker_endpoint'])
    stub = val_pb2_grpc.VALStub(channel)

    async def send_value(snapshot):
        return await publish_snapshot(stub, snapshot, cfg['rpc_timeout_ms'] / 1000)

    worker = None
    if not args.without_lidar:
        worker = threading.Thread(target=sdk_worker, args=(state, sdk_stop), name='mlx-worker', daemon=True)
        worker.start()
    if args.duration:
        loop.call_later(args.duration, stop.set)
    metrics = {}
    started, cpu_started = time.monotonic(), time.process_time()

    async def report():
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=10)
            except asyncio.TimeoutError:
                LOGGER.info('METRICS %s', json.dumps(metrics_summary(state, metrics, started, cpu_started)))

    reporter = asyncio.create_task(report())
    try:
        LOGGER.info('Service started; path=%s, calibration=%s, lidar=%s', SIGNAL_PATH,
                    'VALIDATED' if cfg['calibration'] else 'DISABLED', not args.without_lidar)
        await publish_loop(state, send_value, stop, metrics, cfg['rpc_timeout_ms'] / 1000)
    finally:
        stop.set()
        sdk_stop.set()
        reporter.cancel()
        await asyncio.gather(reporter, return_exceptions=True)
        if worker is not None:
            await asyncio.to_thread(worker.join, 3.0)
            if worker.is_alive():
                LOGGER.error('SDK worker termination deadline exceeded')
        # 정상 종료 시에는 마지막 DRY/WET이 Broker에 무기한 남지 않게 합니다.
        # 이 요청도 실패할 수 있으므로 실패를 숨기지 않고 종료 결과에 기록합니다.
        try:
            errors = await asyncio.wait_for(send_value(dict(value=0, distance_m=None)),
                                            timeout=cfg['rpc_timeout_ms'] / 1000)
            for path, error in errors.items():
                LOGGER.warning('Final unavailable publish failed for %s: %s', path, error)
        except Exception as error:
            LOGGER.warning('Final UNKNOWN publish failed: %s', error)
        await channel.close()
        summary = metrics_summary(state, metrics, started, cpu_started)
        Path(args.log_dir, 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False) + '\n')
        LOGGER.info('FINAL_METRICS %s', json.dumps(summary))
    return 0 if metrics.get('successes') else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default=str(Path(__file__).with_name('config.example.json')))
    parser.add_argument('--log-dir', default='logs')
    parser.add_argument('--duration', type=float, default=0, help='실행 초; 0은 종료 신호까지 실행')
    parser.add_argument('--without-lidar', action='store_true', help='Broker 기반시설 시험: UNKNOWN만 발행')
    parser.add_argument('--check-config', action='store_true')
    args = parser.parse_args()
    try:
        if not math.isfinite(args.duration) or args.duration < 0:
            raise ValueError('duration must be nonnegative and finite')
        cfg = load_config(args.config)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    if args.check_config:
        print('Configuration valid; calibration=' + ('VALIDATED' if cfg['calibration'] else 'DISABLED'))
        if cfg['calibration_error']:
            print('Calibration rejected: ' + cfg['calibration_error'])
        return 0
    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_dir / 'runtime.log', maxBytes=8 * 1024 * 1024, backupCount=1)
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    LOGGER.setLevel(logging.INFO)
    LOGGER.addHandler(handler)
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    LOGGER.addHandler(console)
    frame_handler = RotatingFileHandler(log_dir / 'frames.jsonl', maxBytes=8 * 1024 * 1024, backupCount=1)
    frame_handler.setFormatter(logging.Formatter('%(message)s'))
    FRAME_LOG.setLevel(logging.INFO)
    FRAME_LOG.addHandler(frame_handler)
    return asyncio.run(run_service(args, cfg))


if __name__ == '__main__':
    raise SystemExit(main())
