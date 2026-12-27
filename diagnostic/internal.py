"""Add a three-choice first menu without regenerating the distribution's GRUB."""
import re


def grub_hook():
    # The original grub.cfg sources custom.cfg after its own entries. A nested
    # configfile shows only our choices. Esc returns to the menu underneath.
    return """# Unsplit 09
if [ "$unsplit_original" != "yes" -a -f "$prefix/unsplit-menu.cfg" ]; then
    configfile $prefix/unsplit-menu.cfg
fi
"""


def grub_menu(uuid, esp_uuid):
    if not re.fullmatch("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", uuid):
        raise ValueError("invalid original Mint filesystem UUID")
    if not re.fullmatch("[A-F0-9]{4}-[A-F0-9]{4}", esp_uuid):
        raise ValueError("invalid EFI filesystem UUID")
    # Never select a writable trial on a timer or change the saved default.
    return f"""# Unsplit 09. Linux writes to the existing image on C.
set timeout_style=menu
set timeout=-1
set default=0
menuentry 'Windows' --id unsplit-windows {{
    insmod part_gpt
    insmod fat
    insmod chain
    if search --no-floppy --fs-uuid --set=root {esp_uuid}; then
        chainloader /EFI/Microsoft/Boot/bootmgfw.efi
    fi
}}
menuentry 'Linux' --id unsplit-linux {{
    insmod part_gpt
    insmod ext2
    insmod chain
    if search --no-floppy --fs-uuid --set=unsplitdev {uuid}; then
        chainloader ($unsplitdev)/boot/unsplit-09.efi
    fi
}}
menuentry 'Linux (GRUB)' --id unsplit-grub {{
    set unsplit_original=yes
    export unsplit_original
    configfile $prefix/grub.cfg
}}
"""
