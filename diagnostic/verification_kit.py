"""Build the sealed verification code without trusting either offline root."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import sysconfig
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent


def observer(path):
    with ZipFile(path, "x") as app:
        app.write(HERE / "automatic.py", "__main__.py")
        for package, files in (("manager", ("evidence", "equivalence", "plan")),
                               ("qualification", ("qualify",))):
            app.writestr(package + "/__init__.py", b"")
            for name in files:
                relative = f"{package}/{name}.py"
                app.write(HERE.parent / relative, relative)


def runtime(folder):
    # Isolate the builder's Python and glibc from the Mint tools in /bin.
    # Python's stdlib zip is uncompressed inside the compressed initramfs.
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    lib = folder / "lib"
    dyn = lib / version / "lib-dynload"
    dyn.mkdir(parents=True)
    exe = Path(sys.executable).resolve()
    shutil.copy2(exe, folder / "python")
    std = Path(sysconfig.get_path("stdlib"))
    with ZipFile(lib / (version.replace(".", "") + ".zip"), "x") as archive:
        for path in sorted(std.rglob("*.py")):
            rel = path.relative_to(std)
            if rel.parts[0] not in {"site-packages", "dist-packages", "test", "idlelib", "tkinter"}:
                archive.write(path, str(rel))

    # Only include extensions used by the offline code and the standard encodings.
    script = "import sys; sys.path.insert(0,sys.argv[1]); import manager.evidence; "
    if (folder / "before.json").exists():
        script += "from manager.equivalence import boot_evidence, load; boot_evidence(load(sys.argv[2])); "
    script += ("print(*(m.__file__ for m in tuple(sys.modules.values()) "
               "if str(getattr(m,'__file__',None)).endswith('.so')),sep='\\n')")
    extensions = subprocess.check_output(
        [exe, "-ISB", "-c", script, folder / "check.pyz", folder / "before.json"],
        text=True).splitlines()
    for name in extensions:
        shutil.copy2(name, dyn / Path(name).name)
    for binary in [exe, *extensions]:
        deps = subprocess.check_output(["ldd", binary], text=True)
        if "not found" in deps:
            raise ValueError("missing verification runtime dependency")
        for name in re.findall(r"(/\S+)\s+\(0x", deps):
            target = lib / Path(name).name
            if not target.exists():
                shutil.copy2(name, target)
    if not (lib / "ld-linux-x86-64.so.2").is_file():
        raise ValueError("the private trial requires a glibc x86-64 builder")


def install(root, *, before, persistent, reuse_only):
    for tool in ("trial-clock", "trial-hibernation"):
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-Os", "-static", "-s",
                        HERE / (tool + ".c"), "-o", root / "bin" / tool], check=True)
    if persistent:
        observer(root / "check.pyz")
        for ext in ("timer", "service"):
            shutil.copyfile(HERE / ("unsplit-check." + ext), root / ("unsplit-check." + ext))
    elif not reuse_only:
        if not before or before.get("role") != "original":
            raise ValueError("fresh migration requires a current original Mint boot report")
        folder = root / "verify"
        folder.mkdir()
        (folder / "before.json").write_text(json.dumps(before))
        observer(folder / "check.pyz")
        runtime(folder)
