#!/usr/bin/env python3
"""전송 경로만 시험합니다. DRY/WET 시험값을 실제 센서 판정으로 사용하지 마십시오."""
import argparse
import json
from pathlib import Path
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint', default='127.0.0.1:55556')
    parser.add_argument('--values', nargs='+', type=int, choices=(0, 1, 2), default=[0, 1, 2, 0])
    parser.add_argument('--interval', type=float, default=1)
    args = parser.parse_args()
    if not 0 <= args.interval <= 60:
        parser.error('interval must be in [0, 60]')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'generated'))
    import grpc
    from kuksa.val.v2 import types_pb2 as types, val_pb2 as val, val_pb2_grpc
    path = 'Vehicle.Exterior.RoadSurfaceCondition'
    with grpc.insecure_channel(args.endpoint) as channel:
        stub = val_pb2_grpc.VALStub(channel)

        def publish(code):
            point = types.Datapoint(value=types.Value(uint32=code))
            point.timestamp.GetCurrentTime()
            stub.PublishValue(val.PublishValueRequest(signal_id=types.SignalID(path=path), data_point=point), timeout=3)

        try:
            for code in args.values:
                publish(code)
                print(json.dumps(dict(test_only=True, path=path, published=code)), flush=True)
                time.sleep(args.interval)
        finally:
            # 시험 도구 종료 후 WET/DRY가 실제 결과처럼 남지 않도록 UNKNOWN으로 복원합니다.
            publish(0)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
