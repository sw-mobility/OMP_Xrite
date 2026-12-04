FILESEXTRAPATHS:prepend := ":${THISDIR}/files:"

SRC_URI:append:j721e-sk = "\
    ${@bb.utils.contains('DISTRO_FEATURES', 'xen', 'file://mxc_xen_uboot_sk_bootcmd.patch', '', d)} \
	"

REPLACE_MXC_DEP_BIN_POSTFUNC = ""
REPLACE_MXC_DEP_BIN_POSTFUNC:j721e-sk-k3r5 = "replace_mxc_dep_bin_files"

do_deploy[postfuncs] += "${REPLACE_MXC_DEP_BIN_POSTFUNC}"

replace_mxc_dep_bin_files() {
    for f in ${B}/tiboot3-*.bin; do
        if [[ "$f" == *"gp-evm"* ]]; then
            install -m 644 $f "${DEPLOYDIR}/tiboot3.bin"
        fi
    done

	for f in ${B}/sysfw*.itb; do
        if [[ "$f" == *"gp-evm"* ]]; then
            install -m 644 $f "${DEPLOYDIR}/sysfw.itb"
        fi
	done
}
