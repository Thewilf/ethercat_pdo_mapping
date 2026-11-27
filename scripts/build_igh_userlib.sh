#!/usr/bin/env bash
# Build only the userspace part of the IgH EtherCAT master (ecrt.h + libethercat),
# without kernel modules. Enough to compile and link generated projects on a PC
# or in CI. On the real target, install the full master (kernel modules + service).
#
#   sudo bash scripts/build_igh_userlib.sh [PREFIX]          default PREFIX: /opt/etherlab
#
# Environment: IGH_REPO, IGH_REF (git URL and commit/tag to build).
set -euo pipefail

PREFIX="${1:-/opt/etherlab}"
IGH_REPO="${IGH_REPO:-https://github.com/ribalda/ethercat.git}"   # mirror of the 1.5 branch
IGH_REF="${IGH_REF:-97e7ee64a6b4a2e3847270797cae681b8484a7d0}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

for tool in git autoreconf libtoolize make cc; do
    command -v "$tool" >/dev/null || { echo "missing: $tool (sudo apt install git autoconf automake libtool build-essential)"; exit 1; }
done

echo "• fetching $IGH_REPO @ $IGH_REF"
git clone -q "$IGH_REPO" "$WORK/ethercat"
git -C "$WORK/ethercat" checkout -q "$IGH_REF"

cd "$WORK/ethercat"
./bootstrap >/dev/null 2>&1
./configure --prefix="$PREFIX" --disable-kernel --enable-userlib --disable-tool --disable-eoe \
    --disable-8139too --disable-e100 --disable-e1000 --disable-e1000e --disable-r8169 \
    --disable-generic --disable-ccat --disable-igb >/dev/null
make -C lib -j"$(nproc)" >/dev/null
make -C lib install >/dev/null
install -d "$PREFIX/include"
install -m 644 include/ecrt.h include/ectty.h "$PREFIX/include/"
echo "✓ installed ecrt.h and libethercat into $PREFIX"
