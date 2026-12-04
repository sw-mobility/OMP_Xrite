SUMMARY = "Safe and fast tensor serialization"
DESCRIPTION = "Safetensors provides a safe and fast format for storing tensors."
HOMEPAGE = "https://github.com/huggingface/safetensors"

LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Apache-2.0;md5=89aea4e17d99a7cacdbeed46a0096b10"

PYPI_PACKAGE = "safetensors"

SRC_URI[sha256sum] = "b6b0d6ecacec39a4fdd99cc19f4576f5219ce858e6fd8dbe7609df0b8dc56965"

inherit pypi python_maturin cargo-update-recipe-crates

require ${BPN}-crates.inc

RDEPENDS:${PN} += " \
    python3-core \
"
