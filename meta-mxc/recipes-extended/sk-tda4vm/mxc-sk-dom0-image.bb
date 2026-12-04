require recipes-core/images/tisdk-base-image.bb

LICENSE = "CLOSED"
LIC_FILES_CHKSUM = ""

# Enable Xen and add Xen Packages
require ${@bb.utils.contains('DISTRO_FEATURES', 'xen', 'recipes-extended/images/mxc-image-xen.inc', '', d)}

IMAGE_INSTALL:append = "${@bb.utils.contains('DISTRO_FEATURES', 'xen', ' xen-examples-default ', '', d)}"
IMAGE_BOOT_FILES:append = "${@bb.utils.contains('DISTRO_FEATURES', 'xen', ' boot.fit ', '', d)}"
IMAGE_BOOT_FILES:append = "${@bb.utils.contains('DISTRO_FEATURES', 'xen', ' boot.its ', '', d)}"
IMAGE_BOOT_FILES:append = "${@bb.utils.contains('DISTRO_FEATURES', 'xen', ' xen ', '', d)}"
IMAGE_BOOT_FILES:append = "${@bb.utils.contains('DISTRO_FEATURES', 'xen', ' fitImage ', '', d)}"

DOMU_IMAGE = "mxc-sk-domu"

IMAGE_FSTYPES += " ext4 "
WKS_FILE = "mxc-sk-xen.wks.in"
do_image_wic[depends] += "${DOMU_IMAGE}:do_image_complete"
IMAGE_TYPEDEP:wic = "ext4"

FILESEXTRAPATHS:prepend := "${THISDIR}/files:"
NET_FILES_PATH := "${THISDIR}"

SRC_URI:append = "  \
    file://10-wired.network \
    file://iptables.rules \
    file://sysctl.conf  \
	file://10-bind.network  \
    file://xenbr0.netdev    \
	file://xenbr0.network	\
"

IMAGE_INSTALL:append = " xenbr0-ready "

do_deploy_netconfigs_dom0() {

	install -d ${IMAGE_ROOTFS}${sysconfdir}/systemd/network
    install -m 0644 ${NET_FILES_PATH}/files/10-wired.network ${IMAGE_ROOTFS}${sysconfdir}/systemd/network/

    if ${@bb.utils.contains('DISTRO_FEATURES','xen','true','false',d)}; then
        install -d ${IMAGE_ROOTFS}${sysconfdir}/iptables

        install -m 0644 ${NET_FILES_PATH}/files/iptables.rules ${IMAGE_ROOTFS}${sysconfdir}/iptables/

        install -m 0644 ${NET_FILES_PATH}/files/sysctl.conf ${IMAGE_ROOTFS}${sysconfdir}/
        install -m 0644 ${NET_FILES_PATH}/files/10-bind.network ${IMAGE_ROOTFS}${sysconfdir}/systemd/network/
        
        install -m 0644 ${NET_FILES_PATH}/files/xenbr0.netdev ${IMAGE_ROOTFS}${sysconfdir}/systemd/network/
        install -m 0644 ${NET_FILES_PATH}/files/xenbr0.network ${IMAGE_ROOTFS}${sysconfdir}/systemd/network/
    fi
}

addtask deploy_netconfigs_dom0 after do_rootfs before do_image

export IMAGE_BASENAME = "mxc-sk-dom0${ARAGO_IMAGE_SUFFIX}"

IMAGE_INSTALL:append = " \
    python3-timm \
    python3-h5py \
    python3-matplotlib \
"
