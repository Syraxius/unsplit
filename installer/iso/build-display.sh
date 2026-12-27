#!/bin/bash
# Rebuild the four GRUB modules with the Unsplit EFI display changes.
# Run as a normal user on a Debian x86-64 builder. Never change system modules.
set -euo pipefail
if [ "$#" -ne 2 ]; then
    echo "Usage: $0 DEBIAN_GRUB_SOURCE_DIRECTORY NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")"/../../diagnostic/grub11 && pwd)
src=$(realpath "$1")
out=$(realpath -m "$2")
stock=/usr/lib/grub/x86_64-efi
test ! -e "$out" && test ! -L "$out" || { echo "Choose a new directory" >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$src"
sha256sum --check <<'SHA'
14c4765993f73966dad8dddff258824fe9336395fd852934d03a062e71248869  grub2_2.12-9+deb13u4.debian.tar.xz
157c784912981f24499c917b2a25b6aecb9487065156efbcae97f58798e97f36  grub2_2.12-9+deb13u4.dsc
f3c97391f7c4eaa677a78e090c7e97e6dc47b16f655f04683ebd37bef7fe0faa  grub2_2.12.orig.tar.xz
SHA
dpkg-source -x grub2_2.12-9+deb13u4.dsc "$work/grub"
cd "$work/grub"
./autogen.sh
./configure --with-platform=efi --target=amd64-pe --program-prefix="" --disable-werror \
    --enable-grub-mkfont --disable-grub-emu-usb --enable-grub-themes \
    --with-dejavufont=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf \
    CC=gcc TARGET_CC=gcc PACKAGE_VERSION=2.12-9+deb13u4
make ascii.h widthspec.h
mods=(normal.mod gfxmenu.mod gfxterm.mod efi_gop.mod)
make -j6 -C grub-core "${mods[@]}"
for module in "${mods[@]}"; do
    cmp "grub-core/$module" "$stock/$module"
done
patch --fuzz=0 -p1 < "$here/display.patch"
cp "$here/settle.h" grub-core/video/settle.h
make -j6 -C grub-core "${mods[@]}"
mkdir "$out"
for module in "${mods[@]}"; do
    cp "grub-core/$module" "$out/"
done
cd "$out"
sha256sum "${mods[@]}"
