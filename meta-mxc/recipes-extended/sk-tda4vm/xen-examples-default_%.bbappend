FILESEXTRAPATHS:prepend := ":${THISDIR}/files:"

SRC_URI:append:j721e-sk = " file://mando-sk-domu.cfg "

REMOVE_POSTFUNC = ""
REMOVE_POSTFUNC:j721e-sk = "remove_config_files"

do_install[postfuncs] += "${REMOVE_POSTFUNC}"

remove_config_files() {
	rm -f "${DESTDIR}/${CFG_NAME_DOMU}"
	install -m 644 ${S}/mando-sk-domu.cfg ${DESTDIR}/${CFG_NAME_DOMU}
}
