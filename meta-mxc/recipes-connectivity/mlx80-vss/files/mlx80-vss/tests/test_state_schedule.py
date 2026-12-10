"""새 frame 부재·ROI 변경·느린 송신이 과거 판정을 정상값으로 남기지 않는지 확인합니다."""
import asyncio
import copy
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from road_vss_service import LatestState, classify, load_config, next_deadline_ns, publish_loop, sdk_worker


def calibration():
    # 이 숫자는 단위 시험에만 사용합니다. 실제 보정 파일이나 기본값으로 배포하지 않습니다.
    return dict(validated=True, road_roi_confirmed=True, evidence='synthetic unit-test fixture',
                threshold=100, deadband=10, dry_when='above', intensity_min=0, intensity_max=200,
                depth_min_raw=100, depth_max_raw=3000, min_valid_ratio=0.5)


def config():
    return dict(roi={'corners': [[0, 0], [2, 0], [2, 2], [0, 2]]}, stale_timeout_ms=250,
                publish_period_ms=50, broker_endpoint='127.0.0.1:55556', calibration=None)


def record(timestamp=1_000_000_000):
    return dict(rows=4, cols=4, status='VALID', frame_integrity='VERIFIED',
                valid_pixels=4, valid_ratio=1.0, mean_intensity=120, median_depth_raw=1000,
                frame_received_monotonic_ns=timestamp, frame_complete_monotonic_ns=timestamp)


class StateTests(unittest.TestCase):
    def test_missing_or_unverified_calibration_stays_unknown(self):
        self.assertEqual(classify(record(), None), 0)
        cal = calibration()
        cal['validated'] = False
        self.assertEqual(classify(record(), cal), 0)
        cal = calibration()
        cal['road_roi_confirmed'] = False
        self.assertEqual(classify(record(), cal), 0)

    def test_calibration_rejection_band_and_domain(self):
        cal = calibration()
        for value, expected in [(80, 2), (90, 0), (100, 0), (110, 0), (120, 1), (201, 0)]:
            sample = dict(record(), mean_intensity=value)
            self.assertEqual(classify(sample, cal), expected)
        self.assertEqual(classify(dict(record(), median_depth_raw=3001), cal), 0)
        self.assertEqual(classify(dict(record(), mean_intensity=float('nan')), cal), 0)
        self.assertEqual(classify(dict(record(), frame_integrity='SDK_UNVERIFIED'), cal), 0)

    def test_freshness_expires_at_exact_boundary(self):
        cfg = config(); cfg['calibration'] = calibration()
        state = LatestState(cfg)
        self.assertTrue(state.update(record(), 1))
        self.assertEqual(state.read(1_249_999_999)['value'], 1)
        expired = state.read(1_250_000_000)
        self.assertEqual(expired['value'], 0)
        self.assertEqual(expired['reason'], 'STALE')
        self.assertEqual(expired['frame_age_ms'], 250)

    def test_future_invalid_and_reordered_samples_are_not_valid(self):
        cfg = config(); cfg['calibration'] = calibration()
        state = LatestState(cfg)
        state.update(record(), 1)
        self.assertEqual(state.read(999_999_999)['value'], 0)
        self.assertFalse(state.update(record(900_000_000), 1))
        self.assertEqual(state.read(1_010_000_000)['value'], 1)
        state.update(dict(record(1_020_000_000), status='INSUFFICIENT_DATA'), 1)
        self.assertEqual(state.read(1_030_000_000)['value'], 0)

    def test_valid_reload_invalidates_previous_roi_and_old_worker_result(self):
        cfg = config(); cfg['calibration'] = calibration()
        state = LatestState(cfg)
        state.update(record(), 1)
        changed = copy.deepcopy(cfg)
        changed['roi']['corners'] = [[1, 1], [3, 1], [3, 3], [1, 3]]
        state.reload(changed)
        self.assertEqual(state.revision, 2)
        self.assertEqual(state.read(1_010_000_000)['value'], 0)
        self.assertFalse(state.update(record(1_020_000_000), 1))
        self.assertTrue(state.update(record(1_020_000_000), 2))

    def test_invalid_reload_keeps_the_previous_valid_roi(self):
        cfg = config(); cfg['calibration'] = calibration()
        state = LatestState(cfg)
        state.update(record(), 1)
        bad = copy.deepcopy(cfg); bad['roi']['corners'][1] = [9, 0]
        with self.assertRaises(ValueError):
            state.reload(bad)
        self.assertEqual(state.revision, 1)
        self.assertEqual(state.read(1_010_000_000)['value'], 1)

    def test_mutating_input_cannot_change_stored_inference(self):
        cfg = config(); cfg['calibration'] = calibration()
        state = LatestState(cfg)
        sample = record(); state.update(sample, 1)
        sample['mean_intensity'] = 80
        self.assertEqual(state.read(1_010_000_000)['value'], 1)

    def test_config_rejects_bad_timing_and_missing_calibration_is_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            cfg = config(); cfg.pop('calibration'); cfg['calibration_file'] = 'absent.json'
            path.write_text(json.dumps(cfg))
            loaded = load_config(path)
            self.assertIsNone(loaded['calibration'])
            self.assertTrue(loaded['calibration_error'])
            cfg['publish_period_ms'] = 0
            path.write_text(json.dumps(cfg))
            with self.assertRaises(ValueError):
                load_config(path)

    def test_deadlines_skip_missed_slots_without_drift(self):
        self.assertEqual(next_deadline_ns(50_000_000, 54_000_000, 50_000_000), (100_000_000, 0))
        self.assertEqual(next_deadline_ns(50_000_000, 185_000_000, 50_000_000), (200_000_000, 2))

    def test_nested_config_requires_objects_and_finite_numbers(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            for name, value in [('roi', None), ('roi', []), ('lidar', None),
                                ('lidar', []), ('min_valid_ratio', 10 ** 400)]:
                with self.subTest(name=name, value_type=type(value).__name__):
                    cfg = config(); cfg[name] = value
                    path.write_text(json.dumps(cfg))
                    with self.assertRaises(ValueError):
                        load_config(path)


class ScheduleTests(unittest.IsolatedAsyncioTestCase):
    async def test_slow_sender_keeps_ticking_with_one_inflight_and_one_pending(self):
        state = LatestState(config())
        stop = asyncio.Event()
        metrics = {}
        active, maximum, calls = 0, 0, []

        async def slow_sender(value):
            nonlocal active, maximum
            active += 1; maximum = max(maximum, active)
            calls.append(value['value'])
            try:
                await asyncio.sleep(0.12)
            finally:
                active -= 1

        asyncio.get_running_loop().call_later(0.34, stop.set)
        started = time.monotonic()
        await publish_loop(state, slow_sender, stop, metrics, rpc_timeout_s=0.2)
        self.assertLess(time.monotonic() - started, 0.8)
        self.assertEqual(maximum, 1)
        self.assertGreaterEqual(metrics['ticks'], 5)
        self.assertLessEqual(len(calls), 3)
        self.assertGreater(metrics['replaced_pending'], 0)
        self.assertTrue(all(value == 0 for value in calls))

    async def test_rpc_failures_are_recorded_and_retried_without_tick_stop(self):
        stop = asyncio.Event(); metrics = {}; count = 0

        async def failing_sender(value):
            nonlocal count
            count += 1
            raise ConnectionError('test transport down')

        asyncio.get_running_loop().call_later(0.32, stop.set)
        await publish_loop(LatestState(config()), failing_sender, stop, metrics)
        self.assertGreaterEqual(metrics['ticks'], 5)
        self.assertGreaterEqual(count, 2)
        self.assertGreater(metrics['failures'], 0)
        self.assertGreater(metrics['suppressed'], 0)


class WorkerTests(unittest.TestCase):
    def test_worker_stops_existing_stream_before_configuring_sensor(self):
        from test_sdk_receiver import FakeSensor
        sensor = FakeSensor(require_idle=True)
        self.addCleanup(sensor.close)
        cfg = config()
        cfg.update(min_valid_count=1, min_valid_ratio=0.0)
        cfg['lidar'] = dict(device_ip=sensor.address[0], local_ip='127.0.0.1',
                            port=sensor.address[1], control_timeout_s=0.15)
        stop = threading.Event()
        worker = threading.Thread(target=sdk_worker, args=(LatestState(cfg), stop), daemon=True)
        try:
            worker.start()
            deadline = time.monotonic() + 0.7
            while time.monotonic() < deadline and {'command': 'run'} not in sensor.commands:
                time.sleep(0.01)
        finally:
            stop.set()
            worker.join(timeout=1)
        self.assertFalse(worker.is_alive())
        self.assertIn({'command': 'run'}, sensor.commands)
        self.assertEqual(sensor.commands[0], {'command': 'stop'})


if __name__ == '__main__':
    unittest.main()
