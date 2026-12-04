
do_install:append:j721e-sk() {
	if ${@bb.utils.contains('DISTRO_FEATURES','xen','true','false',d)}; then
		cat <<-EOF >> "${D}${sysconfdir}/udev/mount.ignorelist"
		/dev/mmcblk1p*
		EOF
	fi
}

