# ML-X80 on J721E

The J721E core image includes `mlx80-vss` and `mlx80-databroker`. The provider publishes two VAL v2 signals every 50 ms. `Vehicle.Exterior.RoadSurfaceCondition` uses the official VSS 6.1 catalog. Without validated dry/wet calibration its value is UNKNOWN (0). `Vehicle.Exterior.Lidar.ROI.MeanDistance` is a project extension of type double in meters. A missing, invalid or stale frame produces an unavailable distance.

## Build

In the TI SDK build environment with this layer selected, run:

```sh
bitbake mlx80-vss mlx80-databroker
bitbake mxc-core-image
```

The provider generates VAL v2 Python bindings using the SDK's native grpcio-tools and installs them under its own application directory. The broker recipe targets AArch64 glibc on an x86-64 Linux build machine. BitBake fetches the pinned upstream broker and proto archives, the four Rust 1.97.0 toolchain components and the crates from Cargo.lock. Compilation uses the OE C/C++ toolchain and Cargo's frozen mode. The host needs access to those downloads or a populated download mirror.

## Run on the target

The existing CAN broker uses port 55555. Start the LiDAR broker manually on loopback port 55556 in one terminal. Both signal catalogs must be supplied.

```sh
mlx80-databroker --address 127.0.0.1 --port 55556 --insecure --disable-authorization \
  --vss /usr/share/mlx80-vss/vss/vss-v6.1.json,/usr/share/mlx80-vss/vss/roi-distance.json
```

The example configuration is installed at `/etc/mlx80-vss/config.json`. Check the LiDAR-facing interface, its local address and route. On the recorded TDA4VM setup the sensor was 192.168.1.10, TCP/UDP port 2000, with a secondary board address of 192.168.1.15/24 on eth0. Provision the sensor-side address for your board, preserving its management address and default route. The package installs no network configuration or boot services.

```sh
ip -4 address show
ip route get 192.168.1.10 from 192.168.1.15
python3 /usr/share/mlx80-vss/road_vss_service.py --config /etc/mlx80-vss/config.json --check-config
python3 /usr/share/mlx80-vss/road_vss_service.py --config /etc/mlx80-vss/config.json --log-dir /tmp/mlx80-vss-log
```

For a transport-only check, add `--without-lidar --duration 30` to the provider command. In another terminal read each signal independently. Stop the provider before stopping the broker.

```sh
python3 /usr/share/mlx80-vss/tools/v2_readback.py --path Vehicle.Exterior.RoadSurfaceCondition --wire-type uint32 --subscribe --duration 10
python3 /usr/share/mlx80-vss/tools/v2_readback.py --path Vehicle.Exterior.Lidar.ROI.MeanDistance --wire-type double --subscribe --duration 10
```

## Host tests

In a scratch copy of `files/mlx80-vss`, use a Python environment containing compatible grpcio-tools, grpcio and protobuf packages. The TDA4VM SDK supplies grpcio and grpcio-tools 1.62.2 recipes. The historical host fixture uses grpcio and grpcio-tools 1.76.0 with protobuf 6.33.0. Generate bindings with the toolchain used by the test.

```sh
mkdir -p generated
python3 -m grpc_tools.protoc -Iproto --python_out=generated --grpc_python_out=generated \
  proto/kuksa/val/v2/types.proto proto/kuksa/val/v2/val.proto
python3 -B -m unittest discover -s tests
```

## Third-party sources

- SOSLAB ML-X SDK v2.3.2 at `eb28ced7f3ec763872c56372f1e07c38f68ab60a` supplied the Python receiver. The original is in `files/mlx80-vss/upstream/sdk_python_library.py`. The adapted receiver handles split TCP replies, assembles complete UDP frames and exposes depth and intensity snapshots. Its LGPLv3 and GPLv3 texts are in `vendor/` under the application source.
- The official VSS v6.1 release catalog is distributed with its MPL-2.0 license. The ROI extension is stored separately.
- KUKSA Databroker 0.7.1 uses its upstream release archive, KUKSA proto revision `28bf76ae57085dad425eedd95bc7bd442e1314a7`, and the local socket-reuse patch. The VAL v2 input files retain their Apache-2.0 headers. KUKSA license and notice files accompany the app and broker.
