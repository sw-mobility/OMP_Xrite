SUMMARY = "Boot and storage utilities for MXC images"
LICENSE = "MIT"

PACKAGE_ARCH = "${MACHINE_ARCH}"

inherit packagegroup

BOOT_PACKAGES = " \
    mtd-utils \
    bash \
    util-linux-fdisk \
    util-linux-mkfs \
	e2fsprogs \
	dosfstools \
	pv \
"

RDEPENDS:${PN} += "\
    ${BOOT_PACKAGES} \
"

ERROR_QA:remove = "version-going-backwards"
