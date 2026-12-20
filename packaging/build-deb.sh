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

if [[ -z "${SOURCE_DATE_EPOCH:-}" ]]; then
  if git -C "$ROOT_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    SOURCE_DATE_EPOCH="$(git -C "$ROOT_DIR" log -1 --format=%ct)"
  else
    SOURCE_DATE_EPOCH="1700000000"
  fi
fi
export SOURCE_DATE_EPOCH

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p \
  "$STAGE/DEBIAN" \
  "$STAGE/usr/bin" \
  "$STAGE/usr/share/rigtop/rigtop" \
  "$STAGE/usr/share/man/man1" \
  "$STAGE/usr/share/doc/rigtop" \
  "$OUT_DIR"

for mod in "$ROOT_DIR"/src/rigtop/*.py; do
  install -m 0644 "$mod" "$STAGE/usr/share/rigtop/rigtop/$(basename "$mod")"
done

cat > "$STAGE/usr/bin/rigtop" <<'EOF'
#!/usr/bin/python3
import sys
sys.path.insert(0, "/usr/share/rigtop")
from rigtop.cli import run

if __name__ == "__main__":
    run()
EOF
chmod 0755 "$STAGE/usr/bin/rigtop"

install -m 0644 "$ROOT_DIR/LICENSE" "$STAGE/usr/share/doc/rigtop/copyright"
if [[ -f "$ROOT_DIR/packaging/rigtop.1" ]]; then
  gzip -n9c "$ROOT_DIR/packaging/rigtop.1" > "$STAGE/usr/share/man/man1/rigtop.1.gz"
  chmod 0644 "$STAGE/usr/share/man/man1/rigtop.1.gz"
fi

cat > "$STAGE/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if command -v py3compile >/dev/null 2>&1; then
    py3compile /usr/share/rigtop/rigtop || true
fi
exit 0
EOF
chmod 0755 "$STAGE/DEBIAN/postinst"

cat > "$STAGE/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -e
if command -v py3clean >/dev/null 2>&1; then
    py3clean /usr/share/rigtop/rigtop || true
fi
exit 0
EOF
chmod 0755 "$STAGE/DEBIAN/prerm"

INSTALLED_SIZE="$(du -sk "$STAGE/usr" | awk '{print $1}')"

cat > "$STAGE/DEBIAN/control" <<EOF
Package: rigtop
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: all
Installed-Size: ${INSTALLED_SIZE}
Depends: python3 (>= 3.10), python3-psutil
Recommends: pci.ids | pciutils
Maintainer: Jared <69087334+TheInfamousJrod@users.noreply.github.com>
Homepage: https://github.com/TheInfamousJrod/rigtop
Description: Single-screen, read-only Linux terminal monitor for multi-GPU rigs
 Displays NVIDIA, AMD, and Intel GPU telemetry (including rootless GeForce
 VRAM junction temperatures and NVLink peer pairing) alongside CPU, system
 RAM, ECC, DIMM temperatures, Storage & Network, and process views in one
 SSH session with no root required.
EOF

# Normalize mtimes for reproducible .deb builds.
find "$STAGE" -exec touch -h -d "@${SOURCE_DATE_EPOCH}" {} +

DEB_PATH="${OUT_DIR}/rigtop_${VERSION}_all.deb"
dpkg-deb --root-owner-group --build "$STAGE" "$DEB_PATH"
echo "Built ${DEB_PATH} (SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH})"
