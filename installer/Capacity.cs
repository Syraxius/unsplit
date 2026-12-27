using Microsoft.Win32;
using System;
using System.IO;
using System.Linq;
using System.Threading;

// Upgrade an accepted, reclaimed pair. The previous and new menus
// use distinct UKI filenames, so the old menu remains usable until the swap.
static partial class MigrationRunner {
    public static bool LegacyInstalled(MigrationKit kit,bool shared=false) {
        var legacy=MigrationKit.Previous(shared);
        using (var key=Registry.LocalMachine.OpenSubKey(kit.Journal))
            return legacy!=null && key!=null && (string)key.GetValue("PairedLoader","")==legacy[0];
    }
    static byte[] CheckedBytes(string path,string hash) {
        MigrationKit.Require(MigrationKit.Exists(path) && new FileInfo(path).Length<=128*1024*1024,
            "Missing or unexpected boot file.");
        var bytes=File.ReadAllBytes(path);
        MigrationKit.Require(MigrationKit.Hash(bytes)==hash,"Unrecognized boot file. Update stopped.");
        return bytes;
    }
    static void SaveOnce(string path,byte[] contents) {
        if (!MigrationKit.Exists(path)) MigrationKit.Create(path,contents);
        CheckedBytes(path,MigrationKit.Hash(contents));
    }
    internal static void CapacityFiles(MigrationKit kit,string[] legacy,string dir,string folder,bool commit,
        Action<string,string> swap,bool shared=false) {
        string oldName=shared ? legacy[2] : "mint-09d.efi";
        MigrationKit.Require(!shared || oldName=="mint-cap.efi" || oldName=="mint-v18.efi","Unknown previous boot file.");
        string original=Path.Combine(dir,oldName), kernel=Path.Combine(dir,MigrationKit.Names[0]);
        string menu=Path.Combine(dir,MigrationKit.Names[1]), prefs=Path.Combine(dir,MigrationKit.Names[2]);
        string saved=Path.Combine(folder,shared ? "previous-"+oldName : "previous-boot"), stage=Path.Combine(dir,"capacity.tmp");
        string oldKernel=Path.Combine(saved,oldName), oldMenu=Path.Combine(saved,"unsplitx64.efi");
        MigrationKit.Require(MigrationKit.Exists(dir) && MigrationKit.Exists(folder) && MigrationKit.Exists(prefs) &&
            new FileInfo(prefs).Length==kit.Payload[2].Length && !MigrationKit.Exists(Path.Combine(dir,MigrationKit.Names[3])),
            "Check the existing bootloader and preferences.");
        byte[] settings=File.ReadAllBytes(prefs);
        if (MigrationKit.Exists(saved)) MigrationKit.Require(Directory.Exists(saved),"Backup path is occupied.");
        bool active=MigrationKit.Exists(menu) && new FileInfo(menu).Length==kit.Payload[1].Length &&
            MigrationKit.Hash(File.ReadAllBytes(menu))==kit.Hashes[1];
        var prior=CheckedBytes(active ? oldMenu : menu,legacy[1]);
        var previous=CheckedBytes(active ? oldKernel : original,legacy[0]);
        if (MigrationKit.Exists(original)) CheckedBytes(original,legacy[0]);
        if (MigrationKit.Exists(oldMenu)) CheckedBytes(oldMenu,legacy[1]);
        if (MigrationKit.Exists(oldKernel)) CheckedBytes(oldKernel,legacy[0]);
        if (active || MigrationKit.Exists(kernel)) CheckedBytes(kernel,kit.Hashes[0]);
        if (MigrationKit.Exists(stage)) CheckedBytes(stage,kit.Hashes[1]);
        if (!commit) return;
        Directory.CreateDirectory(saved);
        SaveOnce(oldKernel,previous);
        SaveOnce(oldMenu,prior);
        SaveOnce(kernel,kit.Payload[0]);
        if (!active) {
            SaveOnce(stage,kit.Payload[1]);
            CheckedBytes(menu,legacy[1]);
            swap(stage,menu);
        }
        CheckedBytes(menu,kit.Hashes[1]);
        CheckedBytes(kernel,kit.Hashes[0]);
        MigrationKit.Require(settings.SequenceEqual(File.ReadAllBytes(prefs)),"Preferences changed during upgrade.");
        if (MigrationKit.Exists(original)) {
            CheckedBytes(original,legacy[0]);
            File.Delete(original);
        }
    }
    public static string EnableCapacity(MigrationKit kit,bool commit) {
        using (var mutex=new Mutex(false,@"Global\UnsplitMigration")) {
            if (!mutex.WaitOne(0)) throw new IOException("Another migration is running.");
            try {
                Ac();
                var pc=Inventory.Scan();
                CheckManagedPc(kit,pc);
                OnlyPair(kit);
                long ceiling=MigrationKit.Ceiling(pc.Parts[2].Size);
                bool shared=LegacyInstalled(kit,true);
                long required=shared ? ceiling : 128*LinuxUsage.GiB;
                MigrationKit.Require((shared || LegacyInstalled(kit)) && Progress(kit)=="Completed" && Management(kit).Normal &&
                    kit.Inspect(kit.Folder,required)==CopyState.Returned && !MigrationKit.Exists(kit.Folder+".arm"),
                    "Requires a recognized installation, checked shutdown and matching Mint image.");
                MigrationKit.Require(ceiling>128*LinuxUsage.GiB && ceiling<=1024*LinuxUsage.GiB &&
                    pc.Free>=MigrationKit.Margin+2*LinuxUsage.GiB+(ceiling-required)/32,
                    "Insufficient Windows space for safe expansion.");
                var esp=pc.Parts[0];
                var boot=new BootEntry(new WindowsUefi(),BootEntry.Encode(esp.Id,esp.Start,esp.Size));
                var legacy=MigrationKit.Previous(shared);
                using (var key=Registry.LocalMachine.OpenSubKey(kit.Journal,commit)) {
                    int slot=(int)key.GetValue("Slot",-1);
                    string savedMenu=(string)key.GetValue("MenuHash","");
                    MigrationKit.Require(slot>=256 && slot<512 && boot.IsFirst((ushort)slot) &&
                        (string)key.GetValue("PairedLoader","")==legacy[0] &&
                        (savedMenu==legacy[1] || savedMenu==kit.Hashes[1]),"Check the paired firmware entry first.");
                    Esp(esp.Id,dir=>{
                        if (!MigrationKit.Exists(Path.Combine(dir,MigrationKit.Names[0])))
                            MigrationKit.Require(new DriveInfo(Path.GetPathRoot(dir)).AvailableFreeSpace>
                                kit.Payload[0].Length+kit.Payload[1].Length+16777216,"Not enough EFI space.");
                        CapacityFiles(kit,legacy,dir,kit.Folder,commit,(src,dst)=>{
                            Ac();
                            if (!MoveFileEx(src,dst,0x1|0x8)) throw new System.ComponentModel.Win32Exception();
                        },shared);
                    },false);
                    if (commit) {
                        key.SetValue("ManagedESP",esp.Id.ToString("D"));
                        key.SetValue("MenuHash",kit.Hashes[1]);
                        key.SetValue("PairedLoader",kit.Hashes[0]);
                        key.Flush();
                    }
                    MigrationKit.Require(boot.IsFirst((ushort)slot),"Boot order changed. Inspect the firmware menu.");
                }
                return (commit ? "Installed and verified. Select Mint on restart." : "Boot upgrade checks passed.")+
                    " Target "+Inventory.Space(ceiling)+". Windows margin 42 GiB.";
            } finally { mutex.ReleaseMutex(); }
        }
    }
}
