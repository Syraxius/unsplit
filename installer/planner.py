"""Unsplit desktop preview. Only inventory, estimates and local report comparison."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from queue import Empty, Queue

BASE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(BASE.parent))
from manager.plan import GIB, MIB, linux_report, load, plan

NOTES = {
    "unsupported_linux_profile": "The trial profile covers Linux Mint 22.3 Cinnamon only.",
    "boot_payload_size_unknown": "The running kernel or initramfs could not be measured.",
    "insufficient_efi_space": "The EFI partition is below the estimated budget. Keep existing boot files.",
    "windows_report_required": "Open a Windows report from this same PC to finish the comparison.",
    "insufficient_windows_space": "Windows has too little free space for a full copy.",
    "ntfs_health_unconfirmed": "Windows could not confirm healthy NTFS storage.",
    "full_shutdown_required": "The report could not confirm that Windows hibernation is off.",
    "secure_boot_and_tpm_required": "The encrypted trial requires qualified Secure Boot and TPM 2.0.",
    "physical_unlock_not_qualified": "Automatic BitLocker unlock is unavailable on real PCs.",
    "encryption_unknown_or_transitioning": "Windows encryption status could not be confirmed.",
    "nonadjacent_or_unsupported_reclaim": "The partition layout falls outside the recovery model.",
}


def boot_demo():
    return subprocess.run([sys.executable, "-IB", BASE.parent / "diagnostic/menu_demo.py"],
                          capture_output=True, text=True, errors="replace")


def estimate(linux=None, windows=None, *, demo=False):
    if demo:
        if linux or windows:
            raise ValueError("Sample data cannot be mixed with real reports.")
        linux, windows = (BASE / ("sample-" + side + ".json") for side in ("linux", "windows"))
    left = load(linux) if linux else linux_report()
    right = load(windows) if windows else None
    if not isinstance(left, dict) or (windows and not isinstance(right, dict)):
        raise ValueError("Expected a JSON report object.")
    if right is not None and bool(right.get("sample")) != demo:
        raise ValueError("Select a Windows report from this PC, or use the built-in example.")
    if bool(left.get("sample")) != demo:
        raise ValueError("Use the built-in example for sample reports.")
    result = plan(left, right)
    result.update(sample=demo, windows_free_bytes=right["free"] if right else None,
                  linux_used_bytes=left["used"])
    return result


def summary(r):
    def amount(key, unit=GIB):
        if r[key] is None:
            return "Unknown"
        return f"{r[key]/unit:,.1f} " + ("GiB" if unit == GIB else "MiB")

    rows = [("Linux in use", amount("linux_used_bytes")),
            ("Copy estimate", amount("staging_estimate_bytes")),
            ("Windows free", amount("windows_free_bytes")),
            ("EFI free", amount("efi_free_bytes", MIB))]
    items = []
    if r["additional_gib_to_free_on_windows"]:
        items.append(f"Free at least {r['additional_gib_to_free_on_windows']} GiB on Windows for this estimate.")
    elif r["windows_free_bytes"] is not None:
        items.append("The estimated Linux copy fits in the reported Windows free space.")
    if r["efi_estimate_bytes"] is not None:
        items.append(f"Estimated EFI budget for updates and fallback is {amount('efi_estimate_bytes', MIB)}.")
    items.extend(NOTES.get(key, key.replace("_", " ")) for key in r["blockers"])
    if r["reclaim"] == "requires_verified_winre_relocation":
        items.append("A recovery partition separates Windows and Linux. Its ownership is unverified.")
    items.append("Keep the original partitions. These estimates cannot authorize a migration.")
    return rows, items


def desktop(demo=False):
    import tkinter as tk
    from tkinter import filedialog, ttk
    window = tk.Tk()
    window.title("Unsplit  /  Space planner")
    window.geometry("800x590")
    window.minsize(705, 500)
    navy, teal, paper = "#132841", "#54ebca", "#f3f7f9"
    window.configure(bg=paper)
    style = ttk.Style(window)
    style.theme_use("clam")
    style.configure("Planner.TButton", background="white", foreground=navy,
                    padding=(12, 9), borderwidth=1, font=("Sans", 10, "bold"))
    style.map("Planner.TButton", background=[("pressed", teal), ("active", "#d7faf2")])
    head = tk.Frame(window, bg=navy, padx=28, pady=20)
    head.pack(fill="x")
    tk.Label(head, text="Unsplit", font=("Sans", 21, "bold"), bg=navy, fg=teal).pack(side="left")
    tk.Label(head, text="SPACE PLANNER    /    READ-ONLY PREVIEW", font=("Sans", 10, "bold"),
             bg=navy, fg="white").pack(side="right")
    pane = tk.Frame(window, bg=paper)
    pane.pack(fill="both", expand=True, padx=28, pady=18)
    actions = tk.Frame(pane, bg=paper)
    actions.pack(fill="x")
    title = tk.Label(pane, bg=paper, fg=navy, font=("Sans", 15, "bold"))
    title.pack(anchor="w", pady=(20, 12))
    cards = tk.Frame(pane, bg=paper)
    cards.pack(fill="x")
    bottom = tk.Label(pane, bg=paper, fg="#42576a", font=("Sans", 10),
                      text="Local only   /   No uploads, partition changes or boot settings")
    bottom.pack(side="bottom", pady=(10, 0), anchor="w")
    body = tk.Frame(pane, bg="white")
    body.pack(fill="both", expand=True, pady=(14, 0))
    output = tk.Text(body, wrap="word", font=("Sans", 11), relief="flat", bg="white", fg=navy,
                     padx=16, pady=10, spacing3=6, height=7, width=40, state="disabled")
    scroll = ttk.Scrollbar(body, command=output.yview)
    output.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    output.pack(fill="both", expand=True)

    def render(label, rows, items):
        title.configure(text=label)
        for child in cards.winfo_children():
            child.destroy()
        for index, (name, value) in enumerate(rows):
            card = tk.Frame(cards, bg=navy, padx=10, pady=12)
            cards.columnconfigure(index, weight=1, uniform="metrics")
            card.grid(row=0, column=index, sticky="ew", padx=(0, 6 if index < 3 else 0))
            for text, colour, size in ((name, "#deebf2", 10), (value, teal, 14)):
                tk.Label(card, text=text, font=("Sans", size, "bold"), fg=colour,
                         bg=navy).pack(anchor="w")
        output.configure(state="normal")
        output.delete("1.0", "end")
        output.insert("end", "\n".join(items))
        output.configure(state="disabled")

    def start(mode):
        path = None
        if mode == "windows":
            path = filedialog.askopenfilename(title="Choose unsplit-windows.json",
                                              filetypes=[("Windows report", "*.json")])
            if not path:
                return
        for button in actions.winfo_children():
            button.configure(state="disabled")
        if mode == "boot":
            render("Opening a temporary virtual machine…", [], [
                "Explore the menu with the arrow keys. Press Enter to select and Esc to go back.",
                "Windows and Mint are simulated targets. Select either to finish the demo.",
                "The virtual machine cannot access the host disks or network."])
        else:
            render("Reading reports…", [], [])
        results = Queue()

        def read():
            try:
                if mode == "boot":
                    run = boot_demo()
                    text = (run.stderr if run.returncode else run.stdout).strip().splitlines()
                    label = "Demo unavailable" if run.returncode else "Boot menu demo"
                    results.put((label, [], [text[-1] if text else "Demo closed.",
                                             "Your PC's boot configuration is unchanged."]))
                    return
                report = estimate(windows=path, demo=mode == "demo")
                label = {"demo": "Example only  /  Sample PC", "linux": "This PC  /  Linux",
                         "windows": "This PC  /  Matching partition layout"}[mode]
                results.put((label, *summary(report)))
            except Exception as exc:
                reason = str(exc) if isinstance(exc, ValueError) else "Check the file and local storage tools."
                results.put(("Could not compare this layout", [], [reason,
                             "Use the original Mint desktop with the EFI partition already mounted.",
                             "The example works without access to any disks."]))

        def done():
            try:
                result = results.get_nowait()
            except Empty:
                window.after(50, done)
                return
            render(*result)
            for button in actions.winfo_children():
                button.configure(state="normal")

        threading.Thread(target=read, daemon=True).start()
        done()

    for label, mode in (("Inspect Linux", "linux"), ("Open Windows report…", "windows"),
                        ("Try an example", "demo"), ("Boot menu demo", "boot")):
        ttk.Button(actions, text=label, style="Planner.TButton",
                   command=lambda m=mode: start(m)).pack(side="left", padx=(0, 12))
    render("Will your Linux installation fit?", [], [
        "1. In Windows, open Unsplit and save the report to a USB drive.",
        "2. Restart into your original Linux desktop and open that report here.",
        "3. Compare the estimated copy size with the available Windows and EFI space.",
        "You can also inspect Linux alone, or try the sample without reading either disk.",
        "Boot menu demo opens GRUB in QEMU with simulated operating systems."])
    if demo:
        start("demo")
    window.mainloop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="use synthetic data without inspecting disks")
    parser.add_argument("--boot-demo", action="store_true", help="open GRUB in a disposable QEMU window")
    parser.add_argument("--json", action="store_true", help="print an estimate instead of opening a window")
    parser.add_argument("--linux", type=Path, help="use a saved Linux report with --json")
    parser.add_argument("--windows", type=Path, help="use a saved Windows report with --json")
    args = parser.parse_args()
    if (args.linux or args.windows) and not args.json:
        parser.error("report paths require --json")
    if os.geteuid() == 0:
        parser.error("run the planner from an ordinary desktop account")
    if args.boot_demo:
        if args.json or args.demo:
            parser.error("--boot-demo runs separately from report options")
        run = boot_demo()
        print(run.stderr if run.returncode else run.stdout, end="")
        return run.returncode
    if not args.json:
        if not os.environ.get("DISPLAY"):
            parser.error("start the planner on a graphical desktop or use --json")
        try:
            desktop(args.demo)
        except ImportError:
            parser.error("install python3-tk or use --json")
        return 0
    try:
        result = estimate(args.linux, args.windows, demo=args.demo)
    except (ValueError, OSError, KeyError, AttributeError, TypeError, RecursionError,
            subprocess.SubprocessError) as exc:
        print(str(exc) if isinstance(exc, ValueError) else "Could not read the reports.", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True, indent=2))
    return 2 if result["blockers"] else 0


if __name__ == "__main__":
    sys.exit(main())
