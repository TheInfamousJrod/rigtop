#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <version> [output-dir]" >&2
  exit 1
fi

VERSION="${1#v}"
OUT_DIR="${2:-dist}"
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ ! "$VERSION" =~ ^[0-9][0-9A-Za-z.+~-]*$ ]]; then
  echo "Invalid Debian package version: $VERSION" >&2
  exit 1
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p \
  "$STAGE/DEBIAN" \
  "$STAGE/usr/bin" \
  "$STAGE/usr/share/rigtop" \
  "$STAGE/usr/share/doc/rigtop" \
  "$OUT_DIR"

install -m 0755 "$ROOT_DIR/rigtop" "$STAGE/usr/share/rigtop/rigtop"
for mod in gpu.py gpu_drm.py thermals.py host.py widgets.py state.py gpu_view.py layout.py; do
  install -m 0644 "$ROOT_DIR/$mod" "$STAGE/usr/share/rigtop/$mod"
done

ln -s ../share/rigtop/rigtop "$STAGE/usr/bin/rigtop"
install -m 0644 "$ROOT_DIR/LICENSE" "$STAGE/usr/share/doc/rigtop/copyright"

INSTALLED_SIZE="$(du -sk "$STAGE/usr" | awk '{print $1}')"

cat > "$STAGE/DEBIAN/control" <<EOF
Package: rigtop
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: all
Installed-Size: ${INSTALLED_SIZE}
Depends: python3 (>= 3.10), python3-psutil
Maintainer: Jared <69087334+TheInfamousJrod@users.noreply.github.com>
Homepage: https://github.com/TheInfamousJrod/rigtop
Description: Single-screen, read-only Linux terminal monitor for multi-GPU rigs
 Displays NVIDIA, AMD, and Intel GPU telemetry (including rootless GeForce
 VRAM junction temperatures and NVLink peer pairing) alongside CPU, system
 RAM, ECC, DIMM temperatures, Storage & Network, and process views in one
 SSH session with no root required.
EOF

DEB_PATH="${OUT_DIR}/rigtop_${VERSION}_all.deb"
dpkg-deb --root-owner-group --build "$STAGE" "$DEB_PATH"
echo "Built ${DEB_PATH}"
