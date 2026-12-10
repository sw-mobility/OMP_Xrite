"""실제 protobuf 타입으로 값 없음과 UNKNOWN=0을 구분하는지 검증합니다."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'generated')]
from kuksa.val.v2 import types_pb2 as types
from tools.v2_readback import format_value


class ReadbackTests(unittest.TestCase):
    def test_zero_is_an_actual_uint32_value(self):
        point = types.Datapoint(value=types.Value(uint32=0))
        point.timestamp.seconds, point.timestamp.nanos = 10, 123
        result = format_value(point)
        self.assertEqual(result['value'], 0)
        self.assertEqual(result['timestamp_ns'], 10_000_000_123)
        self.assertEqual(result['wire_type'], 'uint32')

    def test_missing_datapoint_value_is_not_unknown(self):
        self.assertIsNone(format_value(types.Datapoint())['value'])

    def test_wrong_wire_type_is_not_silently_converted(self):
        with self.assertRaises(ValueError):
            format_value(types.Datapoint(value=types.Value(string='DRY')))


if __name__ == '__main__':
    unittest.main()
