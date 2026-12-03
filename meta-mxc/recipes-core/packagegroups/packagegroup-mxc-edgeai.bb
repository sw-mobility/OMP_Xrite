SUMMARY = "EdgeAI utils for MXC Applications"
LICENSE = "MIT"

PACKAGE_ARCH = "${MACHINE_ARCH}"

inherit packagegroup

MXC_EDGEAI_PACKAGES = " \
    ti-tidl \
    ti-tidl-osrt \
    edgeai-dl-inferer-staticdev \
    edgeai-apps-utils-source \
    edgeai-tiovx-modules \
    edgeai-tiovx-kernels \
    ti-rpmsg-char \
    ti-rpmsg-char-examples \
    ti-edgeai-firmware \
    edgeai-gst-apps-dev \
    edgeai-gst-apps-source \
    python3-pygobject \
    gobject-introspection \
    edgeai-tidl-models \
    edgeai-test-data \
"

RDEPENDS:${PN} += "\
    ${MXC_EDGEAI_PACKAGES} \
"

ERROR_QA:remove = "version-going-backwards"