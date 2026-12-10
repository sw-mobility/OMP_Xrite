"""Verify mean-distance freshness and the two emitted VSS values over real local gRPC."""
import asyncio
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'generated')]
import grpc
from kuksa.val.v2 import types_pb2 as types, val_pb2 as val, val_pb2_grpc
import road_vss_service as service
from test_state_schedule import calibration, config, record
from tools.v2_readback import format_value

DISTANCE_PATH = 'Vehicle.Exterior.Lidar.ROI.MeanDistance'
CONDITION_PATH = 'Vehicle.Exterior.RoadSurfaceCondition'


class DistanceStateTests(unittest.TestCase):
    def test_fresh_distance_is_available_without_surface_calibration(self):
        state = service.LatestState(config())
        state.update(dict(record(), mean_distance_m=4.0), 1)
        current = state.read(1_010_000_000)
        self.assertEqual(current['value'], 0)
        self.assertEqual(current.get('distance_m'), 4.0)

    def test_expired_invalid_or_reconfigured_distance_is_unavailable(self):
        state = service.LatestState(config())
        state.update(dict(record(), mean_distance_m=4.0), 1)
        self.assertEqual(state.read(1_249_999_999).get('distance_m'), 4.0)
        self.assertIsNone(state.read(1_250_000_000).get('distance_m'))
        self.assertIsNone(state.read(999_999_999).get('distance_m'))
        state.invalidate('SDK_ERROR')
        self.assertIsNone(state.read(1_010_000_000).get('distance_m'))
        state.update(dict(record(), mean_distance_m=4.0), 1)
        state.reload(config())
        self.assertIsNone(state.read(1_010_000_000).get('distance_m'))

    def test_distance_is_independent_of_the_intensity_classification(self):
        cfg = config()
        cfg['calibration'] = calibration()
        state = service.LatestState(cfg)
        state.update(dict(record(), mean_distance_m=4.0, mean_intensity=120), 1)
        self.assertEqual(state.read(1_010_000_000).get('distance_m'), 4.0)
        self.assertEqual(state.read(1_010_000_000)['value'], 1)
        state.update(dict(record(1_020_000_000), mean_distance_m=4.0, mean_intensity=80), 1)
        self.assertEqual(state.read(1_030_000_000)['value'], 2)
        self.assertEqual(state.read(1_030_000_000).get('distance_m'), 4.0)


class LocalValueService(val_pb2_grpc.VALServicer):
    """A transport fixture, not a substitute for target Databroker validation."""
    def __init__(self):
        self.values = {}
        self.reject_distance = False
        self.condition_history = []

    async def PublishValue(self, request, context):
        path = request.signal_id.path
        if path not in (CONDITION_PATH, DISTANCE_PATH):
            await context.abort(grpc.StatusCode.NOT_FOUND, 'Unexpected signal')
        if path == DISTANCE_PATH and self.reject_distance:
            await context.abort(grpc.StatusCode.NOT_FOUND, 'Distance metadata missing')
        expected = 'uint32' if path == CONDITION_PATH else 'double'
        kind = request.data_point.value.WhichOneof('typed_value')
        if kind is not None and kind != expected:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, 'Wrong VSS wire type')
        self.values[path] = types.Datapoint.FromString(request.data_point.SerializeToString())
        if path == CONDITION_PATH:
            self.condition_history.append(request.data_point.value.uint32)
        return val.PublishValueResponse()

    async def GetValue(self, request, context):
        return val.GetValueResponse(data_point=self.values[request.signal_id.path])


class DistanceTransportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fixture = LocalValueService()
        self.server = grpc.aio.server()
        val_pb2_grpc.add_VALServicer_to_server(self.fixture, self.server)
        port = self.server.add_insecure_port('127.0.0.1:0')
        await self.server.start()
        options = (('grpc.enable_http_proxy', 0),)
        self.channel = grpc.aio.insecure_channel('127.0.0.1:' + str(port), options=options)
        self.reader_channel = grpc.aio.insecure_channel('127.0.0.1:' + str(port), options=options)
        self.stub = val_pb2_grpc.VALStub(self.channel)
        self.reader = val_pb2_grpc.VALStub(self.reader_channel)

    async def asyncTearDown(self):
        await self.reader_channel.close()
        await self.channel.close()
        await self.server.stop(None)

    async def publish(self, snapshot):
        sender = getattr(service, 'publish_snapshot', None)
        self.assertTrue(callable(sender), 'A sender for condition plus distance is missing')
        return await sender(self.stub, snapshot, 1.0)

    async def test_emits_only_condition_and_mean_distance_with_matching_timestamps(self):
        await self.publish(dict(value=1, distance_m=4.0))
        response = await self.reader.GetValue(val.GetValueRequest(signal_id=types.SignalID(path=DISTANCE_PATH)))
        self.assertEqual(response.data_point.value.WhichOneof('typed_value'), 'double')
        self.assertEqual(response.data_point.value.double, 4.0)
        condition = await self.reader.GetValue(val.GetValueRequest(signal_id=types.SignalID(path=CONDITION_PATH)))
        self.assertEqual(condition.data_point.value.uint32, 1)
        self.assertEqual(condition.data_point.timestamp, response.data_point.timestamp)
        self.assertGreater(response.data_point.timestamp.seconds, 0)
        self.assertEqual(set(self.fixture.values), {CONDITION_PATH, DISTANCE_PATH})

    async def test_unavailable_distance_clears_previous_measurement(self):
        await self.publish(dict(value=0, distance_m=4.0))
        await self.publish(dict(value=0, distance_m=None))
        response = await self.reader.GetValue(val.GetValueRequest(signal_id=types.SignalID(path=DISTANCE_PATH)))
        self.assertIsNone(response.data_point.value.WhichOneof('typed_value'))

    async def test_missing_distance_metadata_is_reported_as_partial_failure(self):
        self.fixture.reject_distance = True
        errors = await self.publish(dict(value=0, distance_m=4.0))
        self.assertEqual(set(errors), {DISTANCE_PATH})
        self.assertEqual(errors[DISTANCE_PATH].code(), grpc.StatusCode.NOT_FOUND)
        self.assertEqual(self.fixture.values[CONDITION_PATH].value.uint32, 0)

    async def test_scheduler_passes_the_current_distance_to_the_sender(self):
        now = time.monotonic_ns()
        cfg = config()
        cfg['stale_timeout_ms'] = 1000
        state = service.LatestState(cfg)
        state.update(dict(record(now), mean_distance_m=4.0), 1)
        stop = asyncio.Event()
        received = []

        async def receive(snapshot):
            received.append(snapshot)
            stop.set()

        await asyncio.wait_for(service.publish_loop(state, receive, stop, {}), 1.0)
        self.assertEqual(len(received), 1)
        self.assertIsInstance(received[0], dict)
        self.assertEqual(received[0].get('distance_m'), 4.0)

    async def test_rejected_distance_does_not_delay_condition_stale_transition(self):
        self.fixture.reject_distance = True
        cfg = config()
        cfg['calibration'] = calibration()
        state = service.LatestState(cfg)
        state.update(dict(record(time.monotonic_ns()), mean_distance_m=4.0), 1)
        stop = asyncio.Event()
        asyncio.get_running_loop().call_later(0.34, stop.set)
        with self.assertLogs(service.LOGGER, level='WARNING'):
            await service.publish_loop(state, self.publish, stop, {}, rpc_timeout_s=0.04)
        self.assertGreaterEqual(len(self.fixture.condition_history), 5)
        self.assertEqual(self.fixture.condition_history[-1], 0)


class DistanceReadbackTests(unittest.TestCase):
    def test_double_distance_is_preserved_by_the_independent_reader(self):
        point = types.Datapoint(value=types.Value(double=4.125))
        self.assertEqual(format_value(point, 'double')['value'], 4.125)
        self.assertIsNone(format_value(types.Datapoint(), 'double')['value'])


if __name__ == '__main__':
    unittest.main()
