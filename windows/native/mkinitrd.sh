#!/usr/bin/env bash
# Called by native_lab.py inside a fresh temporary directory.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
modules=$1
root=$(mktemp -d)
trap 'rm -r -- "$root"' EXIT
mkdir -p "$root"/{bin,etc,lib,lib64,proc,sys,dev,run,tmp,host,linux}
cp -L "$(command -v busybox)" "$root/bin/busybox"
ln -s busybox "$root/bin/sh"
cp /etc/mke2fs.conf "$root/etc"
cp -L /lib64/ld-linux-x86-64.so.2 "$root/lib64"
for tool in mke2fs dmsetup e2fsck ntfs-3g.probe; do
    path=$(command -v "$tool")
    cp -L "$path" "$root/bin/$tool"
    ldd "$path" | awk '/=> \// {print $3}' | while read -r lib; do
        cp -L "$lib" "$root/lib/"
    done
done
for name in libahci ahci ntfs3 nls_utf8; do
    src=$(find "$modules/kernel" -name "$name.ko.zst" -print -quit)
    [[ -n "$src" ]] || { echo "Missing $name.ko.zst" >&2; exit 1; }
    zstd -qd "$src" -o "$root/$name.ko"
done
cp "$here"/{init,finish,session} "$root/"
chmod 755 "$root"/{init,finish,session}
cp "$2" "$root/alpine.tar.gz"
(cd "$root" && find . -print0 | cpio -0o --quiet -H newc) > initrd
