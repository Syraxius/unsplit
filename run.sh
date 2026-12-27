#!/usr/bin/env bash
# Build a disposable Linux guest. Only the firmware and fragmentation tests use a temporary
# disk image. No host devices, shared directories or network interfaces.
set -euo pipefail
export LC_ALL=C PATH="$PATH:/usr/sbin:/sbin"

if (( EUID == 0 )); then
    echo "Please run as an ordinary user. No host devices or privileged operations are needed." >&2
    exit 1
fi
here=$(cd "$(dirname "$0")" && pwd)
case ${1:-} in
    --firmware) mode=firmware; shift ;;
    --pool) mode=pool; shift ;;
    --pressure) mode=pressure; shift ;;
    --build-fragment) mode=fragment; shift ;;
    *) mode=capacity ;;
esac
kernel=${1:-/boot/vmlinuz-$(uname -r)}
modules=${2:-/lib/modules/$(uname -r)}
if [[ ! -r "$kernel" || ! -d "$modules/kernel" ]]; then
    echo "Usage: ./run.sh [--firmware|--pool|--pressure] /path/to/readable/vmlinuz /path/to/matching/module-directory" >&2
    exit 1
fi
programs=(mkntfs mke2fs)
drivers=(ntfs3)
if [[ $mode == pressure ]]; then
    programs+=(e2fsck ntfs-3g.probe)
elif [[ $mode == fragment ]]; then
    programs+=(dd cmp cp e2fsck)
elif [[ $mode == firmware ]]; then
    programs+=(blkid)
else
    programs+=(e2fsck dmsetup)
    drivers+=(libcrc32c dm-bufio dm-bio-prison dm-persistent-data dm-thin-pool)
fi
for tool in busybox "${programs[@]}" zstd cpio qemu-system-x86_64; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
root="$tmp/root"
mkdir -p "$root"/{bin,etc,lib,lib64,proc,sys,dev,run,tmp,lin,win}
if [[ $mode == capacity ]]; then
    cp "$here/guest.init" "$root/init"
else
    cp "$here/$mode.init" "$root/init"
fi
chmod 755 "$root/init"
if [[ $mode == pressure ]]; then
    cp "$here/research/bitlocker/capacity" "$root/"
    cp "$here/research/bridge/guard" "$root/"
    mkdir "$root/host" "$root/linux"
fi
cp -L "$(command -v busybox)" "$root/bin/busybox"
ln -s busybox "$root/bin/sh"
cp /etc/mke2fs.conf "$root/etc"
cp -L /lib64/ld-linux-x86-64.so.2 "$root/lib64"
for tool in "${programs[@]}"; do
    path=$(command -v "$tool")
    cp -L "$path" "$root/bin/$tool"
    ldd "$path" | awk '/=> \// {print $3}' | while read -r lib; do
        cp -L "$lib" "$root/lib/"
    done
done
for name in "${drivers[@]}"; do
    src=$(find "$modules/kernel" -name "$name.ko.zst" -print -quit)
    if [[ -z "$src" ]]; then
        echo "Expected Ubuntu's $name.ko.zst under $modules/kernel" >&2
        exit 1
    fi
    zstd -qd "$src" -o "$root/$name.ko"
done
(cd "$root" && find . -print0 | cpio -0o --quiet -H newc) > "$tmp/ramfs"
if [[ $mode == fragment ]]; then cat "$tmp/ramfs"; exit 0; fi
# QEMU normally finds its own firmware. These overrides support unpacked packages.
roms=()
if [[ -n "${QEMU_DATA_DIR:-}" ]]; then roms+=(-L "$QEMU_DATA_DIR"); fi
if [[ $mode == firmware || $mode == pool ]]; then
    source "$here/firmware.sh"
    exit 0
fi
if [[ -n "${QEMU_BIOS:-}" ]]; then roms+=(-bios "$QEMU_BIOS"); fi
ram=768
accel=tcg
cpu=max
if [[ $mode == pressure ]]; then
    ram=1536
    if [[ -r /dev/kvm && -w /dev/kvm ]]; then accel=kvm; cpu=host; fi
fi
timeout 180 qemu-system-x86_64 -nodefaults -no-reboot -machine pc,accel="$accel" \
    -cpu "$cpu" -m "$ram" -smp 2 -display none -serial stdio -nic none "${roms[@]}" \
    -kernel "$kernel" -initrd "$tmp/ramfs" \
    -append 'quiet console=ttyS0 panic=-1 loglevel=4' | tr -d '\r' | tee "$tmp/serial"
grep -qx 'Lab passed' "$tmp/serial" || { echo "Incomplete or failed run" >&2; exit 1; }
