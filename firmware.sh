# Sourced only from run.sh after building its temporary ramfs.
[[ ( ${mode:-} == firmware || ${mode:-} == pool ) && -f "$tmp/ramfs" && -d "$root/bin" ]] || exit 1
usr=${FIRMWARE_USR:-/usr}
syslinux_dir="$usr/lib/syslinux"
ovmf="$usr/share/OVMF"
stub="$usr/lib/systemd/boot/efi/linuxx64.efi.stub"
for tool in x86_64-linux-gnu-objcopy x86_64-linux-gnu-objdump mcopy mmd syslinux sfdisk mkfs.fat; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
for f in "$stub" "$ovmf"/OVMF_{CODE,VARS}_4M.fd "$syslinux_dir/mbr/gptmbr.bin"; do
    [[ -r "$f" ]] || { echo "Missing $f" >&2; exit 1; }
done
# Use the same Linux kernel and initramfs for both firmware paths.
cmdline='console=ttyS0,115200 quiet loglevel=4 panic=-1'
printf '%s\0' "$cmdline" > "$tmp/cmdline"
printf 'ID=unsplit\nNAME="Unsplit"\n' > "$tmp/os-release"
pe_field() {
    x86_64-linux-gnu-objdump -p "$stub" | awk -v field="$1" '$1 == field {print "0x" $2}'
}
address=$(( $(pe_field ImageBase) + $(pe_field SizeOfImage) ))
align=$(pe_field SectionAlignment)
sections=()
append_section() {
    local name=$1 file=$2
    sections+=(--add-section "$name=$file" --change-section-vma "$name=$address"
               --set-section-flags "$name=contents,alloc,load,readonly,data")
    address=$(( (address + $(stat -Lc %s "$file") + align - 1) & ~(align - 1) ))
}
append_section .osrel "$tmp/os-release"
append_section .cmdline "$tmp/cmdline"
append_section .linux "$kernel"
append_section .initrd "$tmp/ramfs"
x86_64-linux-gnu-objcopy "${sections[@]}" "$stub" "$tmp/BOOTX64.EFI"

# The test ESP starts at LBA 2048. Install a legacy loader only on this
# brand-new FAT image. Never install boot code into a host disk.
esp="$tmp/esp.fat"
mkfs.fat -F 32 -h 2048 -n LABESP -C "$esp" 131072
syslinux --install "$esp"
cat > "$tmp/syslinux.cfg" <<CFG
SERIAL 0 115200
DEFAULT lab
PROMPT 0
LABEL lab
  LINUX /vmlinuz
  INITRD /initrd
  APPEND $cmdline
CFG
mmd -i "$esp" ::/EFI ::/EFI/BOOT
mcopy -i "$esp" "$tmp/BOOTX64.EFI" ::/EFI/BOOT/
mcopy -i "$esp" "$kernel" ::/vmlinuz
mcopy -i "$esp" "$tmp/ramfs" ::/initrd
mcopy -i "$esp" "$tmp/syslinux.cfg" ::/

make_disk() {
    local disk=$1 outer=$2 type extra="" size=386M
    case "$outer" in
        ext4) type=0FC63DAF-8483-4772-8E79-3D69D8477DE4 ;;
        ntfs) type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7 ;;
        pool)
            type=0FC63DAF-8483-4772-8E79-3D69D8477DE4
            size=402M
            extra="start=788480, size=32768, type=$type, name=pool-metadata"
            ;;
        *) return 1 ;;
    esac
    truncate -s "$size" "$disk"
    sfdisk --quiet "$disk" <<PARTITIONS
label: gpt
start=2048, size=262144, type=uefi, attrs="LegacyBIOSBootable"
start=264192, size=524288, type=$type
$extra
PARTITIONS
    dd if="$syslinux_dir/mbr/gptmbr.bin" of="$disk" bs=440 count=1 conv=notrunc status=none
    dd if="$esp" of="$disk" bs=1M seek=1 conv=notrunc status=none
    # The setup guest also requires the expected virtio serial and size.
    printf 'BOOTLAB:%s' "$outer" | dd of="$disk" bs=1M seek=129 conv=notrunc status=none
    sfdisk --verify "$disk" >/dev/null
}

firmware_boot() {
    local disk=$1 fw=$2 stage=$3 outer=$4 inner=$5
    local serial=lab-readonly readonly=on
    local args=("${roms[@]}")
    if [[ $stage == setup ]]; then serial=lab-provision; readonly=off; fi
    if [[ $mode == pool && $stage == root ]]; then
        # The kernel thin-pool driver opens the data device for writing even
        # when metadata and logical volumes are read-only. Use a private copy.
        cp --reflink=auto --sparse=always "$disk" "$tmp/boot-copy.raw"
        disk="$tmp/boot-copy.raw"
        serial="lab-root-$inner"
        readonly=off
    fi
    if [[ $fw == UEFI ]]; then
        cp "$ovmf/OVMF_VARS_4M.fd" "$tmp/vars.fd"
        args+=(-drive "if=pflash,format=raw,unit=0,readonly=on,file=$ovmf/OVMF_CODE_4M.fd"
               -drive "if=pflash,format=raw,unit=1,file=$tmp/vars.fd")
    elif [[ -n ${QEMU_BIOS:-} ]]; then
        args+=(-bios "$QEMU_BIOS")
    fi
    echo "=== $fw $stage | $inner in $outer"
    timeout 120 qemu-system-x86_64 -nodefaults -no-reboot -machine q35,accel=tcg \
        -cpu max -m 768 -smp 2 -display none -serial stdio -nic none "${args[@]}" \
        -drive "file=$disk,format=raw,if=none,id=lab,readonly=$readonly" \
        -device "virtio-blk-pci,drive=lab,serial=$serial,bootindex=1" \
        | tr -d '\r' | tee "$tmp/boot.log"
    grep -Fxq "PASS $fw $stage $inner in $outer" "$tmp/boot.log" || {
        echo "Missing guest success marker" >&2
        exit 1
    }
}
if [[ $mode == pool ]]; then
    disk="$tmp/pool.raw"
    make_disk "$disk" pool
    firmware_boot "$disk" UEFI setup pool both
    for fw in UEFI BIOS; do
        for inner in ext4 ntfs; do
            firmware_boot "$disk" "$fw" root pool "$inner"
        done
    done
    echo "Block pool lab passed"
    return 0
fi
for outer in ntfs ext4; do
    if [[ $outer == ntfs ]]; then inner=ext4; else inner=ntfs; fi
    disk="$tmp/$outer.raw"
    make_disk "$disk" "$outer"
    firmware_boot "$disk" UEFI setup "$outer" "$inner"
    firmware_boot "$disk" UEFI root "$outer" "$inner"
    firmware_boot "$disk" BIOS root "$outer" "$inner"
done
echo "Firmware lab passed"
