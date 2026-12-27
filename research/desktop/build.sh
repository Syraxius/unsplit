#!/usr/bin/env bash
# Run only in the temporary directory made by desktop.py.
set -euo pipefail
export PATH="$PATH:/usr/lib/systemd:/usr/sbin:/sbin"
here=$(cd "$(dirname "$0")" && pwd)
kernel=$1
modules=$2
id=$3
[[ $id = main || $id = fallback ]]
root=$(mktemp -d)
trap 'rm -r -- "$root"' EXIT
mkdir -p "$root"/{bin,lib,lib64,etc,dev,proc,sys,run,tmp,outer,system,base,extra,merged}
cp -L "$(command -v busybox)" "$root/bin/busybox"
ln -s busybox "$root/bin/sh"
cp /etc/mke2fs.conf "$root/etc/mke2fs.conf"
cp -L /lib64/ld-linux-x86-64.so.2 "$root/lib64/"
for prog in mke2fs e2fsck ntfs-3g.probe cp; do
    path=$(command -v "$prog")
    cp -L "$path" "$root/bin/"
    ldd "$path" | awk '/=> \//{print $3}' | while read -r lib; do cp -L "$lib" "$root/lib/"; done
done
for name in libahci ahci ntfs3 nls_utf8 nls_iso8859-1 overlay; do
    mod=$(find "$modules/kernel" -name "$name.ko.zst" -print -quit)
    test -n "$mod"
    zstd -qd "$mod" -o "$root/$name.ko"
done
cp "$here"/{init,shutdown,observe,login.py} "$root/"
cp "$here/../../qualification/qualify.py" "$root/"
chmod 755 "$root"/{init,shutdown,observe,login.py}
echo "$id" >"$root/entry"
(cd "$root" && find . -print0 | cpio -0o --quiet -H newc) >ramfs
ukify build --linux="$kernel" --initrd=ramfs --stub=/usr/lib/systemd/boot/efi/linuxx64.efi.stub \
  --cmdline="console=tty0 console=ttyS0,115200 quiet systemd.mask=snapd.service systemd.mask=snapd.socket systemd.mask=serial-getty@ttyS0.service panic=-1 unsplit.entry=$id" --os-release='ID=ubuntu' \
  --no-sign-kernel --secureboot-private-key=lab.key --secureboot-certificate=lab.pem --output="$id.efi"
sbverify --cert lab.pem "$id.efi"
