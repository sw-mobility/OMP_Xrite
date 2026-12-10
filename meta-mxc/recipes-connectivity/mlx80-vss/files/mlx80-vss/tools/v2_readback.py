#!/usr/bin/env python3
"""LiDAR 서비스와 독립된 KUKSA v2 현재값·metadata·Subscribe 검증 클라이언트."""
import argparse
import json
from pathlib import Path
import sys
import time

SIGNAL_PATH = 'Vehicle.Exterior.RoadSurfaceCondition'


def format_value(point, expected_type='uint32'):
    """값 없음은 None으로 유지합니다. 공식 UNKNOWN=0과 혼동하지 않습니다."""
    kind = point.value.WhichOneof('typed_value') if point.HasField('value') else None
    if kind is not None and kind != expected_type:
        raise ValueError('expected ' + expected_type + ' wire value, received ' + kind)
    return dict(value=getattr(point.value, kind) if kind else None, wire_type=kind,
                timestamp_ns=point.timestamp.seconds * 1_000_000_000 + point.timestamp.nanos)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint', default='127.0.0.1:55556')
    parser.add_argument('--path', default=SIGNAL_PATH)
    parser.add_argument('--wire-type', choices=('uint32', 'double'), default='uint32')
    parser.add_argument('--metadata', action='store_true')
    parser.add_argument('--subscribe', action='store_true')
    parser.add_argument('--duration', type=float, default=10)
    parser.add_argument('--expect', type=float)
    args = parser.parse_args()
    if not 0 < args.duration <= 86400:
        parser.error('duration must be in (0, 86400]')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'generated'))
    import grpc
    from kuksa.val.v2 import types_pb2 as types, val_pb2 as val, val_pb2_grpc

    # Producer의 상태나 SDK를 import하지 않습니다. 공개 endpoint/path/proto만
    # 사용하므로 이 도구의 재시작은 센서 수신을 중단시키지 않습니다.
    observed, reconnects = 0, 0
    deadline = time.monotonic() + args.duration
    with grpc.insecure_channel(args.endpoint) as channel:
        stub = val_pb2_grpc.VALStub(channel)
        if args.metadata:
            response = stub.ListMetadata(val.ListMetadataRequest(root=args.path.rsplit('.', 1)[0]), timeout=3)
            entry = next(m for m in response.metadata if m.path == args.path)
            print(json.dumps(dict(path=entry.path, data_type=types.DataType.Name(entry.data_type),
                                  entry_type=types.EntryType.Name(entry.entry_type),
                                  has_allowed_values=entry.HasField('allowed_values'))), flush=True)
        while time.monotonic() < deadline:
            try:
                if args.subscribe:
                    response = stub.Subscribe(val.SubscribeRequest(signal_paths=[args.path], buffer_size=0),
                                              timeout=max(0.01, deadline - time.monotonic()))
                    points = (r.entries[args.path] for r in response if args.path in r.entries)
                else:
                    point = stub.GetValue(val.GetValueRequest(signal_id=types.SignalID(path=args.path)), timeout=3).data_point
                    points = (point,)
                for point in points:
                    result = dict(path=args.path, observed_monotonic_ns=time.monotonic_ns(),
                                  **format_value(point, args.wire_type))
                    print(json.dumps(result), flush=True)
                    observed += 1
                    if args.expect is not None and result['value'] != args.expect:
                        raise ValueError('readback differs from --expect')
                if not args.subscribe:
                    break
            except grpc.RpcError as error:
                if error.code() == grpc.StatusCode.DEADLINE_EXCEEDED and time.monotonic() >= deadline:
                    break
                reconnects += 1
                print(json.dumps(dict(event='RPC_ERROR', code=error.code().name, details=error.details())), file=sys.stderr)
                time.sleep(min(0.5, max(0, deadline - time.monotonic())))
    print(json.dumps(dict(event='READBACK_SUMMARY', observations=observed, reconnects=reconnects)), flush=True)
    return 0 if observed else 1


if __name__ == '__main__':
    raise SystemExit(main())
