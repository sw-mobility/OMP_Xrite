SUMMARY = "PyTorch Image Models"
DESCRIPTION = "PyTorch Image Models (timm)"
HOMEPAGE = "https://github.com/huggingface/pytorch-image-models"

LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Apache-2.0;md5=89aea4e17d99a7cacdbeed46a0096b10"

PYPI_PACKAGE = "timm"

SRC_URI[sha256sum] = "6e71e1f67ac80c229d3a78ca58347090514c508aeba8f2e2eb5289eda86e9f43"

inherit pypi python_pep517 setuptools3-base

DEPENDS += "python3-pdm-backend-native"

RDEPENDS:${PN} += " \
    python3-core \
    torch \
    torchvision \
    python3-pyyaml \
    python3-huggingface-hub \
    python3-safetensors \
"
