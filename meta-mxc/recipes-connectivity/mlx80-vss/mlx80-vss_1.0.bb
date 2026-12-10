SUMMARY = "ML-X80 LiDAR provider and readback tools for KUKSA VAL v2"
LICENSE = "CLOSED & LGPL-3.0-only & MPL-2.0 & Apache-2.0"
LIC_FILES_CHKSUM = "file://vendor/LICENSE.SOSLAB;md5=b5b6bed06dd8ed68f00c26d0b4cede89 \
                    file://vendor/LICENSE.VSS;md5=9741c346eef56131163e13b9db1241b3 \
                    file://vendor/LICENSE.KUKSA;md5=86d3f3a95c324c9479bd8986968f4327"

SRC_URI = "file://mlx80-vss"
S = "${WORKDIR}/mlx80-vss"
B = "${WORKDIR}/build"

inherit python3native

DEPENDS += "python3-grpcio-tools-native python3-protobuf-native"
RDEPENDS:${PN} += "python3-modules python3-grpcio python3-protobuf"
CONFFILES:${PN} += "${sysconfdir}/mlx80-vss/config.json"

do_compile() {
    install -d ${B}/generated
    ${PYTHON} -m grpc_tools.protoc -I${S}/proto \
        --python_out=${B}/generated --grpc_python_out=${B}/generated \
        ${S}/proto/kuksa/val/v2/types.proto ${S}/proto/kuksa/val/v2/val.proto
    # Keep the private bindings first even when another kuksa package is installed.
    for pkg in kuksa kuksa/val kuksa/val/v2; do
        touch ${B}/generated/$pkg/__init__.py
    done
}

do_install() {
    app=${D}${datadir}/mlx80-vss
    install -d "$app/vendor" "$app/tools" "$app/vss" "$app/generated/kuksa/val/v2"
    install -m 0644 ${S}/road_vss_service.py ${S}/roi_stats.py "$app/"
    install -m 0644 ${S}/vendor/libsoslab_ml.py ${S}/vendor/LICENSE.* \
        ${S}/vendor/COPYING.GPL3 ${S}/vendor/NOTICE.KUKSA.md "$app/vendor/"
    install -m 0644 ${S}/tools/v2_readback.py ${S}/tools/v2_test_publish.py "$app/tools/"
    install -m 0644 ${S}/vss/*.json "$app/vss/"
    for pkg in kuksa kuksa/val kuksa/val/v2; do
        install -m 0644 ${B}/generated/$pkg/*.py "$app/generated/$pkg/"
    done
    install -d ${D}${sysconfdir}/mlx80-vss
    install -m 0644 ${S}/config.example.json ${D}${sysconfdir}/mlx80-vss/config.json
    ln -s ${sysconfdir}/mlx80-vss/config.json "$app/config.example.json"
}

FILES:${PN} += "${datadir}/mlx80-vss"
