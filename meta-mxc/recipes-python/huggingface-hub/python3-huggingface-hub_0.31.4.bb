SUMMARY = "Client library to download and publish models on the Hugging Face Hub"
HOMEPAGE = "https://github.com/huggingface/huggingface_hub"

LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Apache-2.0;md5=89aea4e17d99a7cacdbeed46a0096b10"

PYPI_PACKAGE = "huggingface_hub"

SRC_URI[sha256sum] = "5a7bc710b9f9c028aee5b1476867b4ec5c1b92f043cb364d5fdc54354757e4ce"

inherit pypi python_setuptools_build_meta

RDEPENDS:${PN} += " \
    python3-core \
    python3-filelock \
    python3-fsspec \
    python3-packaging \
    python3-pyyaml \
    python3-requests \
    python3-tqdm \
    python3-typing-extensions \
"
