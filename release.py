"""Create a reproducible, source-only alpha archive, including its license."""
import hashlib
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
VERSION = "0.1.0-alpha.32"
PRIVATE_KEY_MARKER = b"PRIVATE " + b"KEY-----"
# Explicitly enumerate release files. Never recurse into a working VM or build.
FILES = {
    "": """
        .github/workflows/check.yml .github/workflows/release.yml .github/ISSUE_TEMPLATE/bug.md
        .github/ISSUE_TEMPLATE/qualification.md .github/PULL_REQUEST_TEMPLATE.md
        .gitattributes .gitignore CHANGELOG.md LICENSE README.md SECURITY.md CONTRIBUTING.md
        ROADMAP.md PLAN.md CITATION.cff verify_release.py unsplit-qualify unsplit
        check.sh fragment.init firmware-results.txt firmware.init firmware.sh guest.init
        lean-toolchain pool-results.txt pool.init pressure.init pressure-results.txt release.py results.txt run.sh
    """,
    "ci/": """
        Dockerfile build.sh bundle.py gate.py promote.sh rehearse.py upgrade_fixture.py
    """,
    "diagnostic/": """
        README.md build.py init.c storage.h verify.py results.txt ram-check ram_check.py
        cycles.py cycles.h cycles.csv persistence.py persist.h system.h alpine-session
        desktop.py desktop.sha256 desktop-init desktop-session studio.c share.h visit.py
        automatic.py clock_lab.py internal-init capacity-init gpu-ready mint-start mint_start.py internal-shutdown internal.py internal_lab.py
        migrate-init reclaimed-init mint-secure mint-bitlocker mint-transfer mint-preview mint-preview-nvidia mint-session-nvidia migration_kit.py migration_lab.py
        mint-auto mint-menu-proof mint-servicing.c
        ntfs-junction-fixture.c repack_shutdown.py shutdown_lab.py standalone.py standalone_lab.py menu_demo.py
        trial-clock.c trial-hibernation.c trial-init trial.py trial_collect.py trial_lab.py
        unsplit-check.service unsplit-check.timer verification_kit.py
        grub11/display.patch grub11/menu.cfg grub11/settle.h grub11/start.cfg grub11/theme.txt
        grub11/migration.cfg grub11/migration.txt
        gu604vi/90-unsplit-gpu-wait.conf
    """,
    "installer/": """
        iso/vm.py iso/catalog.json iso/build_guest.py iso/stock_trial.py iso/deploy-init iso/prepare-lab iso/discover-lab
        iso/build-display.sh iso/native-init iso/native.cfg iso/discover-root iso/prepare-native iso/native_lab.py iso/io_lab.py Native.cs NativeApp.cs IsoShell.cs Readiness.cs Brand.cs
        iso/power_lab.py iso/secure_boot_lab.py iso/mint_secure.py iso/mint_kernel.py iso/mint_modules.py iso/mint_package.py iso/mint_bitlocker.py iso/recovery-prompt.c iso/measured_lab.py iso/measured-init
        iso/protected_boot.py iso/protected_lab.py iso/owner_lab.py iso/protected-host iso/restart-check.c RestartRequest.cs ProtectedSetup.cs OwnerRequest.cs MintSlots.cs MintSession.cs MintImageAccess.cs
        iso/protected-tpm iso/pcr-phase iso/protected.cfg iso/protected.sbat
        iso/mint_menu.py iso/mint-menu.cfg MintMenu.cs BootProfile.cs NativeProfile.cs SecurePage.cs iso/boot_profile.py iso/switch-proof iso/sign_profile.py
        iso/fedora.py iso/nested.py iso/import-root iso/import_vm.py iso/debian_trial.py iso/RESULTS.md
        iso/Trial.cs iso/export_trial.py iso/native.py iso/probe iso/rehearse.py iso/snapshot.py iso/README.md
        README.md MIGRATION.md Planner.cs IsoPage.cs ManagePage.cs Storage.cs Firmware.cs Migration.cs Management.cs Capacity.cs MintMedia.cs Setup.cs live_lab.py Planner.wxs planner.py sample-linux.json sample-windows.json
        unsplit.desktop unsplit.svg build.py firstboot.py verify.py Reclaim.ps1
    """,
    "docs/": """
        BACKGROUND.md WHITEPAPER.md COMPATIBILITY.md RELEASE.md MANAGER.md EQUIVALENCE.md storage.svg free-space.svg
        ALPHA.md BOOT-SAFETY.md unified-storage.png boot-menu.png windows-preview.png unsplit-iso.png
    """,
    "qualification/": """
        README.md RELEASE.md qualify.py benchmark.py review.py ProtectedReadiness.ps1 PowerCycle.ps1
    """,
    "tests/": """
        test_gate.py test_release.py test_diagnostic.py test_qualify.py test_desktop.py test_plan.py test_store.py test_manager.py test_bridge.py test_benchmark.py test_review.py preflight.ps1
        test_visit.py visit.ps1 test_equivalence.py test_boot_safety.py owner_storage.py storage_faults.py ProtectedTrial.cs OwnerTests.cs OwnerTrial.cs protected-readiness.ps1
        test_mint_secure.py mint_signed_boot.py mint-fixture mint-guest MintTrial.cs MintPreview.cs MintSlotTests.cs
        MintMenuTests.cs ProfileTests.cs signed_app_lab.py
        test_iso.py test_automatic.py test_internal.py test_standalone.py test_trial08.py test_trial_clock.py
        test_trial_hibernation.py trial08.ps1 test_planner.py WindowsTests.cs MigrationTests.cs NativeTests.cs NativeUiTests.cs reclaim.ps1 installer.ps1 report_fixture.ps1
    """,
    "manager/": """
        Migration.lean compare.py rehearsal.txt faults.py fault-results.txt machine.py plan.py reclaim.py store.py visit.py
        Equivalence.lean compare_equivalence.py equivalence.py evidence.py
    """,
    "research/bridge/": """
        README.md results.txt desktop fragment.py guard login.py observe pressure.txt runner.py seed shutdown
    """,
    "research/desktop/": """
        README.md build.sh init observe login.py shutdown desktop.py results.txt
    """,
    "research/bitlocker/": """
        .gitignore README.md TPM.md Handoff.lean init finish session capacity tpm-boot
        lab.py test_lab.py test_space.py uki.sh setup.cmd probe.cmd results.txt
        tpm-results.txt shared-results.txt roundtrip.py roundtrip-init mint_roundtrip.py mint-roundtrip-init make-fixture.sh
        fixture_input.py fixture-prompt.c test_fixture_input.py
        home.py home_guest.py home_disk.py home-init home-observe home-shutdown home-control.ps1 home-volume.ps1 test_home.py
        system_trial.py system-volume.ps1 SystemTrial.cs
    """,
    "windows/": """
        Unsplit.ps1 Visit.ps1 Trial08.ps1 INSTALL.md README.md Window.lean build.py checkpoints.py fault_campaign.py fault-results.txt filter.c fixture.py
        flat.cmd flat.py lab.py managed-results.txt managed_vm.py media.py
        native_lab.py prepare.cmd probe.c results.txt start.cmd test_checkpoints.py
        test_native.py test_window.c unsplit.py window.h
    """,
    "windows/native/": """
        Budget.lean Checkpoint.lean README.md audit.xml check-volume.cmd deploy.cmd
        desktop.cmd finish init installed.cmd maintenance.cmd meter.c mkinitrd.sh
        pressure.cmd results.txt session verify.py
    """,
}


def manifest():
    paths = sorted(base + name for base, names in FILES.items() for name in names.split())
    if not paths or len(paths) != len(set(paths)):
        raise ValueError("missing or duplicate release paths")
    for name in paths:
        p = Path(name)
        if p.is_absolute() or ".." in p.parts or p.as_posix() != name or "\\" in name:
            raise ValueError("unsafe release path")
    return paths


def checked_source(root, name):
    path = root / name
    if (path.resolve(strict=True) != path or not path.is_file() or
            path.stat().st_nlink != 1 or path.stat().st_size > (2 * 1024 * 1024 if name == "docs/unified-storage.png" else 256 * 1024)):
        raise ValueError(f"unexpected source path or size: {name}")
    data = path.read_bytes()
    # Only checksum-pinned public artwork and synthetic UI captures are allowed.
    screenshots = {
        "docs/unified-storage.png": "86c1e885c39c5eec557bf5b3ae1277bfb02442ff2d0a0f6fabc1e7b841fecd58",
        "docs/unsplit-iso.png": "aa43d2d54653e3b3e45b457d4e9c61fc838823ba6547bed05161598505a286b9",
        "docs/boot-menu.png": "46f1423793d20c79afbd4eafc9cf107061cd4e2d3b76aa6a5e2b794ef7d6e942",
        "docs/windows-preview.png": "20e97832f4a0e8042280de1c35142a22de7dacededb3466bf89f67e7d7dffb17",
    }
    if name in screenshots:
        if hashlib.sha256(data).hexdigest() != screenshots[name]:
            raise ValueError("unexpected screenshot")
        return data
    if (b"\0" in data or PRIVATE_KEY_MARKER in data or
            re.search(rb"(?<!\d)(?:\d{6}-){7}\d{6}(?!\d)", data) or
            re.search(rb"\b(?:github_pat_|gh[pousr]_)[a-zA-Z0-9_]{32,}", data)):
        raise ValueError(f"binary or credential material: {name}")
    data.decode("utf-8")
    return data


def build(destination=None):
    folder = destination if destination is not None else ROOT / "dist"
    folder.mkdir(exist_ok=True)
    if folder.is_symlink():
        raise ValueError("refusing linked output directory")
    prefix = "unsplit-" + VERSION
    archive = folder / (prefix + ".zip")
    sidecar = Path(str(archive) + ".sha256")
    if sidecar.exists() or sidecar.is_symlink():
        raise FileExistsError(sidecar)
    entries = []
    for name in manifest():
        data = checked_source(ROOT, name)
        item = ZipInfo(prefix + "/" + name)
        item.create_system = 3
        executable = name in ("check.sh", "run.sh", "unsplit-qualify", "unsplit",
                              "diagnostic/internal-init", "diagnostic/internal-shutdown")
        item.external_attr = (0o100755 if executable else 0o100644) << 16
        entries.append((item, data))
    with ZipFile(archive, "x") as package:
        for item, data in entries:
            package.writestr(item, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    with sidecar.open("x") as out:
        out.write(f"{checksum}  {archive.name}\n")
    print(f"{len(entries)} source files in {archive}\nSHA-256 {checksum}")
    return archive


if __name__ == "__main__":
    build()
