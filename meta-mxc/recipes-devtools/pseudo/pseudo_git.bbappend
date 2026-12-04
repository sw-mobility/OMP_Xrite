# Scarthgap pseudo backport
#
# Based on the Scarthgap maintenance update containing:
# - pseudo 1.9.3
# - openat2 interception fix
# - fallback for older kernel headers

PV = "1.9.3+git"
SRCREV = "43cbd8fb4914328094ccdb4bb827d74b1bac2046"

FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI:remove = " \
	file://0001-configure-Prune-PIE-flags.patch \
	file://glibc238.patch \
"

