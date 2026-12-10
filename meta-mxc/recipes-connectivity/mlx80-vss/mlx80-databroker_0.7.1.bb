SUMMARY = "KUKSA 0.7.1 broker for the ML-X80 VAL v2 provider"
LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://LICENSE;md5=86d3f3a95c324c9479bd8986968f4327"

# Keep the v4 lockfile and its compiler independent of the SDK toolchain.
# Link the AArch64 binary against the OE target sysroot.
RUST_VERSION_MLX80 = "1.97.0"
KUKSA_PROTO_REV = "28bf76ae57085dad425eedd95bc7bd442e1314a7"
RUST_DIST = "https://static.rust-lang.org/dist"
RUST_BUILD_TRIPLE = "x86_64-unknown-linux-gnu"
RUST_TARGET_TRIPLE = "aarch64-unknown-linux-gnu"

SRC_URI = "https://github.com/eclipse-kuksa/kuksa-databroker/archive/refs/tags/${PV}.tar.gz;downloadfilename=kuksa-databroker-${PV}.tar.gz;name=broker \
           https://github.com/eclipse-kuksa/kuksa-proto/archive/${KUKSA_PROTO_REV}.tar.gz;downloadfilename=kuksa-proto-${KUKSA_PROTO_REV}.tar.gz;name=proto \
           ${RUST_DIST}/rustc-${RUST_VERSION_MLX80}-${RUST_BUILD_TRIPLE}.tar.xz;name=rustc \
           ${RUST_DIST}/cargo-${RUST_VERSION_MLX80}-${RUST_BUILD_TRIPLE}.tar.xz;name=cargo \
           ${RUST_DIST}/rust-std-${RUST_VERSION_MLX80}-${RUST_BUILD_TRIPLE}.tar.xz;name=hoststd \
           ${RUST_DIST}/rust-std-${RUST_VERSION_MLX80}-${RUST_TARGET_TRIPLE}.tar.xz;name=targetstd \
           file://databroker-reuseaddr.patch"
SRC_URI[broker.sha256sum] = "d52843928fec7cea607fa72f9681a226a2fc748325ff7900a3da586a1134fc6b"
SRC_URI[proto.sha256sum] = "40270607ebe71e4c768a9ceaa91f1cafeaf1936224afc34dc4662dc908765703"
SRC_URI[rustc.sha256sum] = "0a8787303c88b018af61b5c53a0c7024d516d175e623eeab35a35eab11dbcad0"
SRC_URI[cargo.sha256sum] = "5c5bc94af02797b699bb7d4e85b356192eab9fb50376053a1e6edf509fcf7129"
SRC_URI[hoststd.sha256sum] = "0c43618128a7a6b96b0b04c04cf7b28dd52fb0991a74c9615fbd1a684ff88712"
SRC_URI[targetstd.sha256sum] = "b6a90dab26527f17e7e395e24b2d79976e30432c41feb073fe920d3b26b709a0"
require mlx80-databroker-crates.inc

COMPATIBLE_HOST = "aarch64.*-linux.*"
COMPATIBLE_HOST:libc-musl = "^$"
python () {
    if d.getVar("BUILD_ARCH") != "x86_64" or d.getVar("BUILD_OS") != "linux":
        raise bb.parse.SkipRecipe("The pinned Rust build tools require x86_64 Linux")
}

inherit pkgconfig
DEPENDS += "cmake-native"
S = "${WORKDIR}/kuksa-databroker-${PV}"
B = "${WORKDIR}/build"
MLX80_TOOLCHAIN = "${WORKDIR}/mlx80-rust"
export CARGO_HOME = "${WORKDIR}/cargo_home"
export CARGO_TARGET_DIR = "${B}/target"

do_configure() {
    for component in rustc-${RUST_VERSION_MLX80}-${RUST_BUILD_TRIPLE} \
                     cargo-${RUST_VERSION_MLX80}-${RUST_BUILD_TRIPLE} \
                     rust-std-${RUST_VERSION_MLX80}-${RUST_BUILD_TRIPLE} \
                     rust-std-${RUST_VERSION_MLX80}-${RUST_TARGET_TRIPLE}; do
        sh "${WORKDIR}/$component/install.sh" --prefix="${MLX80_TOOLCHAIN}" --disable-ldconfig
    done
    cp -R ${WORKDIR}/kuksa-proto-${KUKSA_PROTO_REV}/kuksa ${S}/proto/
    cat > ${CARGO_HOME}/config.toml <<EOF
[source.crates-io]
replace-with = "bitbake"
[source.bitbake]
directory = "${CARGO_HOME}/bitbake"
EOF
    cat > ${B}/target-linker <<EOF
#!/bin/sh
exec ${CC} ${LDFLAGS} "\$@"
EOF
    cat > ${B}/host-linker <<EOF
#!/bin/sh
exec ${BUILD_CC} ${BUILD_LDFLAGS} "\$@"
EOF
    chmod 0755 ${B}/target-linker ${B}/host-linker
}

do_compile() {
    export PATH="${MLX80_TOOLCHAIN}/bin:$PATH"
    export CARGO_PROFILE_RELEASE_STRIP="none"
    export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER="${B}/target-linker"
    export CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER="${B}/host-linker"
    export CC_aarch64_unknown_linux_gnu="${CC}" AR_aarch64_unknown_linux_gnu="${AR}"
    export CC_x86_64_unknown_linux_gnu="${BUILD_CC}" AR_x86_64_unknown_linux_gnu="${BUILD_AR}"
    export CXX_x86_64_unknown_linux_gnu="${BUILD_CXX}" CXX_aarch64_unknown_linux_gnu="${CXX}"
    export CFLAGS_x86_64_unknown_linux_gnu="${BUILD_CFLAGS}" CXXFLAGS_x86_64_unknown_linux_gnu="${BUILD_CXXFLAGS}"
    export CXXFLAGS_aarch64_unknown_linux_gnu="${CXXFLAGS}"
    export CFLAGS_aarch64_unknown_linux_gnu="${CFLAGS}"
    export RUSTFLAGS="--remap-path-prefix=${WORKDIR}=/usr/src/debug/${PN}"
    cargo build --manifest-path ${S}/Cargo.toml --frozen --release \
        --target ${RUST_TARGET_TRIPLE} --bin databroker ${@oe.utils.parallel_make_argument(d, '-j %d')}
}

do_install() {
    install -d ${D}${bindir} ${D}${datadir}/mlx80-databroker
    install -m 0755 ${CARGO_TARGET_DIR}/${RUST_TARGET_TRIPLE}/release/databroker ${D}${bindir}/mlx80-databroker
    install -m 0644 ${S}/LICENSE ${S}/NOTICE.md ${D}${datadir}/mlx80-databroker/
}
