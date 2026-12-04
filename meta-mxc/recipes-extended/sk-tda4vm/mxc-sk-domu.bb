#require recipes-core/images/mxc-core-image.inc
require recipes-core/images/tisdk-base-image.bb

LICENSE = "CLOSED"
LIC_FILES_CHKSUM = ""

FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI:append = "file://20-wired.network"

IMAGE_FSTYPES:prepend = "ext4 "

do_deploy_netconfigs_domU() {
	install -d ${IMAGE_ROOTFS}${sysconfdir}/systemd/network/
	install -m 0644 ${THISDIR}/files/20-wired.network ${IMAGE_ROOTFS}${sysconfdir}/systemd/network/
}

IMAGE_INSTALL:remove = " \
		xen-tools-xenstat \
		xen-tools-xenmon \
		${XEN_KERNEL_MODULES} \
		xen-tools \
		qemu \
"

IMAGE_INSTALL += " openssh-sftp \
	openssh-sftp-server \
	base-files \
	systemd \
	busybox \
	busybox-inittab \
	busybox-syslog \
"


# Increase the freespace
IMAGE_ROOTFS_EXTRA_SPACE ?= "54000"

# Update hostname to mxcdomu.
update_hostname() {
    DOMU_HOSTNAME="mxc-sk-domu"
  	echo "${DOMU_HOSTNAME}" > ${IMAGE_ROOTFS}${sysconfdir}/hostname
}
ROOTFS_POSTPROCESS_COMMAND += "update_hostname;"
addtask deploy_netconfigs_domU after do_rootfs before do_image

# The domU partition will be increased after the first image boot.
# Allow yocto to add some extra space required for an initial boot based on
# the default overhead factor (IMAGE_OVERHEAD_FACTOR). Avoid adding extra space
# here (IMAGE_ROOTFS_EXTRA_SPACE), unless necessary.
IMAGE_ROOTFS_EXTRA_SPACE = "0"

export IMAGE_BASENAME = "mxc-sk-domu${ARAGO_IMAGE_SUFFIX}"
