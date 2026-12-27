"""Build the installed and one-time menus from a paired, unsigned GRUB image."""
import hashlib
from pathlib import Path
import re
import tarfile

from diagnostic.standalone import FONT_SIZES, solid_tile

SOURCE = Path(__file__).resolve().parents[1] / "diagnostic/grub11"


def member(image, name):
    path = "boot/grub/" + name
    key = path.encode() + b"\0"
    if image.count(key) != 1:
        raise ValueError("missing or ambiguous GRUB asset " + name)
    pos = image.index(key)
    item = tarfile.TarInfo.frombuf(image[pos:pos+512], "utf-8", "strict")
    if not item.isfile() or item.name != path or not 0 < item.size < 32768:
        raise ValueError("invalid memdisk asset")
    return pos, image[pos+512:pos+512+item.size]


def replace(image, name, text):
    # Use exactly the same tar blocks, including padding. No module, font, ESP
    # identity, paired kernel hash or PE section boundary can shift.
    pos, old = member(image, name)
    header = bytearray(image[pos:pos+512])
    blocks = (len(old)+511)//512
    capacity = blocks*512
    body = text.encode("ascii")
    if len(body) > capacity:
        raise ValueError("migration screen too large")
    body = body.ljust(max(len(old), len(body)), b"\n")
    header[124:136] = ("%011o\0" % len(body)).encode()
    header[148:156] = b" " * 8
    header[148:156] = ("%06o\0 " % sum(header)).encode()
    result = image[:pos] + bytes(header) + body.ljust(capacity,b"\0") + image[pos+512+capacity:]
    if len(result) != len(image) or member(result, name)[1] != body:
        raise ValueError("GRUB asset readback failed")
    return result


def render(size):
    theme = (SOURCE / "migration.txt").read_text()
    theme = re.sub(r'(DejaVu Sans (?:Bold|Regular) )(\d+)"',
                   lambda m: m[1] + str(round(int(m[2])*size/20)) + '"', theme)
    return re.sub(r"(item_height|item_spacing|item_icon_space)=(\d+)",
                  lambda m: f"{m[1]}={round(int(m[2])*size/20)}", theme)


def desktop(source):
    """Supply the opaque desktop needed by gfxmenu on every submenu transition."""
    pixel = solid_tile("101b2a")
    key = b"boot/grub/back.png\0"
    names = [f"theme-{size}.txt" for size in FONT_SIZES]
    if key not in source:
        # The first two 11M themes each have a three-block body. Remove
        # whitespace to give back.png two blocks without moving any modules,
        # changing the PE size or touching the surrounding memdisk entries.
        chunks = []
        start = member(source, names[0])[0]
        for offset, name in enumerate(names[:2]):
            pos, body = member(source, name)
            if pos != start + offset * 2048 or not 1024 < len(body) <= 1536:
                raise ValueError("unsupported legacy theme block layout")
            if b"desktop-image" in body or body.count(b"desktop-color:") != 1:
                raise ValueError("unexpected GRUB background")
            text = body.replace(b"desktop-color:", b'desktop-image: "back.png"\ndesktop-color:')
            text = re.sub(rb"(?m)^ +", b"", text.replace(b" = ", b"="))
            if not 512 < len(text) <= 1024:
                raise ValueError("theme will not fit the reserved blocks")
            header = tarfile.TarInfo.frombuf(source[pos:pos+512], "ascii", "strict")
            header.size = len(text)
            chunks.extend([header.tobuf(tarfile.USTAR_FORMAT), text.ljust(1024, b"\0")])
        header = tarfile.TarInfo("boot/grub/back.png")
        header.size = len(pixel)
        chunks.extend([header.tobuf(tarfile.USTAR_FORMAT), pixel.ljust(512, b"\0")])
        replacement = b"".join(chunks)
        if len(replacement) != 4096:
            raise ValueError("bad theme patch length")
        source = source[:start] + replacement + source[start+4096:]
    if member(source, "back.png")[1] != pixel:
        raise ValueError("unexpected desktop bitmap")
    for name in names:
        body = member(source, name)[1].decode("ascii")
        if "desktop-image" not in body and body.count("desktop-color:") == 1:
            body = body.replace("desktop-color:", 'desktop-image: "back.png"\ndesktop-color:')
            source = replace(source, name, body)
        if re.findall(r'(?m)^desktop-image: "(.*)"$', body) != ["back.png"]:
            raise ValueError("missing or ambiguous desktop image")
    return source


def regular(source):
    """Refresh the reviewed 11M menu in older kits without changing its pairing."""
    normal = member(source, "menu.cfg")[1].decode("ascii")
    marker = "# Read only known keys."
    if normal.count(marker) != 1:
        raise ValueError("unknown paired GRUB menu")
    front, tail = normal.split(marker)
    tail = marker + tail.rstrip("\n")
    ids = re.findall(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', tail)
    if len(ids) != 1:
        raise ValueError("missing or ambiguous original Mint UUID")
    template = (SOURCE / "menu.cfg").read_text(encoding="ascii")
    current = template[template.index(marker):].replace("@MINT_EFI@", "mint-09d.efi")
    normalized = tail.replace(ids[0], "@MINT@")
    # Hash only the reviewed, machine-independent legacy menu body. Reject
    # unknown/custom menus rather than silently replacing their boot actions.
    updated = source
    if normalized != current.rstrip("\n"):
        if hashlib.sha256(normalized.encode("ascii")).hexdigest() not in (
                "5c81b14fe80567e230ce2864fa45aca167d0f9020a0db339fcf4289ee06027b1",
                "77977137f09adeae29da6246eac6ed554718e40d4234cc106fe2df1d7fd5ed17"):
            raise ValueError("unsupported boot menu, rebuild the paired seed")
        updated = replace(source, "menu.cfg", front + current.replace("@MINT@", ids[0]))
    updated = desktop(updated)
    for name in ("grub.cfg", "mint.sha256"):
        if member(updated, name) != member(source, name):
            raise ValueError("regular menu pairing changed")
    return updated


def launcher(source):
    normal = member(source, "menu.cfg")[1].decode()
    start = normal.index("if loadfont (memdisk)/boot/grub/fonts/unicode.pf2")
    end = normal.index("\n# Read only known keys.", start)
    display = normal[start:end].strip()
    if "set us_settle=yes" not in display or "menuentry" in display:
        raise ValueError("unrecognized GRUB display setup")
    menu = (SOURCE / "migration.cfg").read_text().replace("@DISPLAY@", display)
    image = replace(source, "menu.cfg", menu)
    for size in range(12, 65, 4):
        image = replace(image, f"theme-{size}.txt", render(size))
    if member(image,"grub.cfg") != member(source,"grub.cfg") or member(image,"mint.sha256") != member(source,"mint.sha256"):
        raise ValueError("pairing changed")
    return image
