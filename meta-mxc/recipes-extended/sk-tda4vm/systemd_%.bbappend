REMOVE_SERVICE_POSTFUNC = ""
REMOVE_SERVICE_POSTFUNC:j721e-sk = "remove_network_files"

do_install[postfuncs] += "${REMOVE_SERVICE_POSTFUNC}"

remove_network_files() {
    rm -f ${D}${sysconfdir}/systemd/network/10-eth.network 
    rm -f ${D}${sysconfdir}/systemd/network/15-eth.network 
}
