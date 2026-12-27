#!/usr/bin/env bash
set -euo pipefail
export PATH="$PATH:/usr/lib/systemd:/usr/sbin:/sbin"
here=$(cd "$(dirname "$0")" && pwd)
root=$(mktemp -d)
trap 'rm -r -- "$root"' EXIT
slot=$1
[[ $slot = xa || $slot = xb ]]
image=${6:-$slot}
authority=${7:-}
capacity=${8:-small}
[[ $capacity = small || $capacity = shared || $capacity = desktop ]]
[[ $image =~ ^(xa|xb|upgrade|other)$ ]]
[[ -z $authority || $authority = policy || $authority = independent ]]
modules=$2
kernel=$3
alpine=$4
stub=$5
mkdir -p "$root"/{bin,lib,lib64,etc,tmp,proc,sys,dev,run,linux,host,token}
cp -L "$(command -v busybox)" "$root/bin/busybox"
ln -s busybox "$root/bin/sh"
cp /etc/mke2fs.conf "$root/etc/mke2fs.conf"
cp -L /lib64/ld-linux-x86-64.so.2 "$root/lib64/"
programs=(mke2fs e2fsck cryptsetup ntfs-3g.probe)
cmdline='console=ttyS0,115200 quiet panic=-1'
if [[ $capacity = desktop ]]; then
    programs+=(cp rsync dmsetup dd cmp)
    mkdir "$root"/{base,extra,merged,source}
    bridge="$here/../bridge"
    cp "$bridge"/{desktop,seed,shutdown,observe,login.py,guard} "$root/"
    cp "$here/../../qualification/qualify.py" "$root/"
    chmod 755 "$root"/{shutdown,observe,login.py}
    cmdline="console=tty0 $cmdline systemd.mask=serial-getty@ttyS0.service systemd.mask=snapd.service systemd.mask=snapd.socket"
fi
policy=()
if [[ -n $authority ]]; then
    programs+=(systemd-creds systemd-pcrextend)
    cp "$here/tpm-boot" "$root/"
    # Loaded dynamically by systemd, so ldd alone misses these libraries.
    cp -L /usr/lib/x86_64-linux-gnu/libtss2-{esys.so.0,mu.so.0,sys.so.1,rc.so.0,tcti-device.so.0} "$root/lib/"
    policy=(--pcr-private-key="$authority.key" --pcr-public-key="$authority.pem"
            --pcr-banks=sha256 --phases=enter-initrd)
fi
for name in "${programs[@]}"; do
    bin=$(command -v "$name")
    cp -L "$bin" "$root/bin/"
    ldd "$bin" | awk '/=> \//{print $3}' | while read -r lib; do cp -L "$lib" "$root/lib/";done
done
drivers=(libahci ahci ntfs3 nls_utf8 nls_iso8859-1 dm-crypt dm-zero cryptd crypto_simd aesni-intel ccm af_alg algif_hash algif_skcipher algif_aead)
if [[ $capacity = desktop ]]; then drivers+=(overlay); fi
for name in "${drivers[@]}"; do
    src=$(find "$modules/kernel" -name "$name.ko.zst" -print -quit)
    test -n "$src" || { echo "missing $name";exit 1; }
    zstd -qd "$src" -o "$root/$name.ko"
    echo "$name" >>"$root/module-order"
done
cp "$here"/{init,finish,session} "$root/"
if [[ $capacity != small ]]; then
    cp "$here/capacity" "$root/"
fi
chmod 755 "$root"/{init,finish,session}
echo "$slot" >"$root/id"
if [[ $capacity != desktop ]]; then cp "$alpine" "$root/alpine.tar.gz"; fi
(cd "$root" && find . -print0 | cpio -0o --quiet -H newc) >ramfs
if [[ $capacity = desktop ]]; then
    zstd -q -f -6 ramfs -o ramfs.zst
    mv ramfs.zst ramfs
fi
ukify build --linux="$kernel" --initrd=ramfs --stub="$stub" --cmdline="$cmdline" --os-release='ID=unsplit' --no-sign-kernel --secureboot-private-key=lab.key --secureboot-certificate=lab.pem "${policy[@]}" --output="$image.efi"
sbverify --cert lab.pem "$image.efi"
if [[ $capacity = desktop ]]; then exit 0; fi
mkfs.fat -F32 -n USLINUX -C "$image.raw" 98304
mmd -i "$image.raw" ::/EFI ::/EFI/BOOT
mcopy -i "$image.raw" "$image.efi" ::/EFI/BOOT/BOOTX64.EFI
