SUMMARY = "Wait for xenbr0 before starting Xen guests"
DESCRIPTION = "Ensure xenbr0 is configured before xendomains.service starts"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = "file://xenbr0-ready.service"

S = "${WORKDIR}"

inherit systemd

do_install() {
    install -d ${D}${systemd_system_unitdir}

    sed 's|@SYSTEMD_UNITDIR@|${systemd_unitdir}|g' \
        ${WORKDIR}/xenbr0-ready.service \
        > ${D}${systemd_system_unitdir}/xenbr0-ready.service

    chmod 0644 ${D}${systemd_system_unitdir}/xenbr0-ready.service
}

FILES:${PN} += "${systemd_system_unitdir}/xenbr0-ready.service"

SYSTEMD_SERVICE:${PN} = "xenbr0-ready.service"
SYSTEMD_AUTO_ENABLE:${PN} = "enable"
