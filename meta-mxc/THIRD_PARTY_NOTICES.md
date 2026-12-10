# Third-party notices for VSS and the SOSLAB ML-X SDK

## COVESA Vehicle Signal Specification

The VSS 4.0 and 6.1 catalogs are distributed under the Mozilla Public License 2.0 (MPL-2.0). [License text](recipes-connectivity/mlx80-vss/files/mlx80-vss/vendor/LICENSE.VSS) · [COVESA licensing guidance](https://covesa.github.io/vehicle_signal_specification/license/index.html)

- **VSS 4.0** — The catalog bundled with KUKSA Databroker 0.5.0 omits the `uuid` field from each node of the upstream `vss_rel_4.0.json` catalog. The package includes the modified JSON source, its notice and the MPL-2.0 text. [Upstream release](https://github.com/COVESA/vehicle_signal_specification/releases/tag/v4.0) · [Modified catalog](recipes-connectivity/kuksa/files/config/vss_4.0.json) · [Package notice](recipes-connectivity/kuksa/files/config/VSS-4.0-NOTICE.txt)
- **VSS 6.1** — The ML-X80 application includes an unmodified copy of the upstream release asset `vss.json` as `vss-v6.1.json`. The application defines its ROI extension in a separate file. [Upstream release](https://github.com/COVESA/vehicle_signal_specification/releases/tag/v6.1) · [Release catalog](recipes-connectivity/mlx80-vss/files/mlx80-vss/vss/vss-v6.1.json) · [ROI extension](recipes-connectivity/mlx80-vss/files/mlx80-vss/vss/roi-distance.json)

The ML-X80 application uses the Eclipse KUKSA VAL v2 interface to publish VSS signals. Its two protocol definition files carry Apache-2.0 headers. [Protocol definitions](recipes-connectivity/mlx80-vss/files/mlx80-vss/proto/kuksa/val/v2) · [Apache-2.0 text](recipes-connectivity/mlx80-vss/files/mlx80-vss/vendor/LICENSE.KUKSA) · [Eclipse KUKSA notice](recipes-connectivity/mlx80-vss/files/mlx80-vss/vendor/NOTICE.KUKSA.md)

## SOSLAB ML-X SDK v2.3.2

The ML-X80 application includes the original SOSLAB Python receiver and a modified version. The upstream SDK repository provides the GNU Lesser General Public License version 3 in its root `LICENSE`. Both the LGPLv3 text and the GPLv3 terms it incorporates are included with the modified receiver. [Upstream license](https://github.com/SOSLAB-github/ML-X_SDK/blob/eb28ced7f3ec763872c56372f1e07c38f68ab60a/LICENSE) · [LGPLv3 text](recipes-connectivity/mlx80-vss/files/mlx80-vss/vendor/LICENSE.SOSLAB) · [GPLv3 text](recipes-connectivity/mlx80-vss/files/mlx80-vss/vendor/COPYING.GPL3)

- **Original receiver** — `upstream/sdk_python_library.py` is an unmodified copy of `MLX_API/pylibsoslab/libsoslab_ml.py` at commit `eb28ced7f3ec763872c56372f1e07c38f68ab60a`. [Upstream source](https://github.com/SOSLAB-github/ML-X_SDK/blob/eb28ced7f3ec763872c56372f1e07c38f68ab60a/MLX_API/pylibsoslab/libsoslab_ml.py) · [Bundled original](recipes-connectivity/mlx80-vss/files/mlx80-vss/upstream/sdk_python_library.py)
- **Modified receiver** — The 2026-10-28 adaptation processes single-echo depth and intensity frames and changes frame assembly, socket waits and reconnection handling. The modified Python source is distributed under LGPLv3. [Modified source](recipes-connectivity/mlx80-vss/files/mlx80-vss/vendor/libsoslab_ml.py)
