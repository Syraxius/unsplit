#!/bin/bash
# No loop devices or mounts. Use only empty files under a new private directory.
set -euo pipefail
umask 077
if [[ $EUID == 0 || $# != 1 || -z "$1" ]]; then
    echo 'Run as an ordinary user with one new directory name.' >&2
    exit 1
fi
mkdir -m700 -- "$1"
cd -- "$1"
diskid=$(cat /proc/sys/kernel/random/uuid)
partid=$(cat /proc/sys/kernel/random/uuid)
label="Unsplit-$(cut -c 1-8 <<<"$partid")"
truncate -s 512M raw
sfdisk --quiet --no-reread --no-tell-kernel raw <<END
label: gpt
label-id: $diskid
unit: sectors
start=2048,size=1044480,type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7,uuid=$partid
END
truncate -s 510M vol
mkntfs -qQF -s 512 -p 2048 -H 255 -S 63 -L "$label" vol 2>mklog || { cat mklog;exit 1; }
printf '%s\n' "$partid" > token
mkdir root
cp token root/test-id
truncate -s 96M inner
mkfs.ext4 -q -L UnsplitDemo -U "$partid" -d root -F inner
ntfscp -f vol token /UNSPLIT-DISPOSABLE.txt
ntfscp -f vol inner /test.ext4
rm inner
dd if=vol of=raw bs=1M seek=1 conv=notrunc,sparse status=none
qemu-img convert -f raw -O vhdx -o subformat=dynamic,block_size=1048576 raw "$label.vhdx"
qemu-img compare -f raw -F vhdx raw "$label.vhdx"
sha256sum "$label.vhdx" >info
echo "$diskid" >>info
echo "$partid" >>info
cat info
rm raw vol token root/test-id mklog
rmdir root
