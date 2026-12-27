using System;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

enum ManageAction { Detach, Delete, Reattach, RemoveMenu, RestoreMenu }

// One paired image. Never infer permission to delete a file from a directory
// listing, a display name or a button label. Pending actions require new consent.
sealed class ManagedMint {
    public const string Name="Linux Mint 22.3 Zena";
    public readonly string Image, Pending;
    public readonly bool Menu;
    public bool Normal { get { return Menu && Image=="Attached" && Pending==""; } }
    public string Record { get { return Image+"|"+(Menu?"on":"off")+"|"+Pending; } }
    public ManagedMint(string record="Attached|on|") {
        var fields=record.Split('|');
        MigrationKit.Require(fields.Length==3 && new[]{"Attached","Detached","Deleted"}.Contains(fields[0]) &&
            (fields[1]=="on" || fields[1]=="off") &&
            (fields[2]=="" || Enum.GetNames(typeof(ManageAction)).Contains(fields[2])),"Invalid management record.");
        Image=fields[0]; Menu=fields[1]=="on"; Pending=fields[2];
    }
    public bool Allows(ManageAction action) {
        if (Pending!="" && action.ToString()!=Pending) return false;
        switch (action) {
            case ManageAction.Detach: return Image=="Attached";
            case ManageAction.Delete: return Image!="Deleted";
            case ManageAction.Reattach: return Image!="Attached";
            case ManageAction.RemoveMenu: return Menu;
            case ManageAction.RestoreMenu: return !Menu;
            default: return false;
        }
    }
    public ManagedMint Next(ManageAction action,string typed) {
        MigrationKit.Require(Allows(action),"Refresh the management page before continuing.");
        if (action==ManageAction.Detach || action==ManageAction.Delete)
            MigrationKit.Require(typed==Name,"Type the exact distribution name.");
        string image=action==ManageAction.Delete ? "Deleted" : action==ManageAction.Detach ? "Detached" :
            action==ManageAction.Reattach ? "Attached" : Image;
        bool enabled=action==ManageAction.RestoreMenu || (Menu && action!=ManageAction.RemoveMenu);
        return new ManagedMint(image+"|"+(enabled?"on":"off")+"|");
    }
    public static void CheckSingle(MigrationKit kit,string[] registrations,string[] folders) {
        MigrationKit.Require(registrations.Length==1 && registrations[0]==kit.Token &&
            folders.Length==1 && String.Equals(folders[0],kit.Folder,StringComparison.OrdinalIgnoreCase),
            "Another installation or an unexpected image folder was found. Keep all images and boot files.");
    }
    // Retain preferences and the verified historical backup for recovery. No
    // recursive cleanup, glob deletion or access to another vendor's EFI files.
    void CheckFiles(MigrationKit kit,string dir,string seed,ManagedMint target) {
        MigrationKit.Require(MigrationKit.Exists(dir) && Directory.Exists(dir),"Unsplit EFI folder is missing.");
        string backup="menu-"+seed+".bak";
        foreach (string path in Directory.EnumerateFileSystemEntries(dir)) {
            string file=Path.GetFileName(path);
            if (MigrationKit.Names.Take(3).Contains(file,StringComparer.OrdinalIgnoreCase)) continue;
            MigrationKit.Require(file==backup && MigrationKit.Exists(path) && new FileInfo(path).Length==kit.Payload[1].Length &&
                MigrationKit.Hash(File.ReadAllBytes(path))==seed,"Unexpected EFI file. Check the Unsplit directory.");
        }
        for (int i=0;i<3;i++) {
            string path=Path.Combine(dir,MigrationKit.Names[i]);
            bool before=i==2 || (Menu && (i==1 || Image=="Attached"));
            bool after=i==2 || (target.Menu && (i==1 || target.Image=="Attached"));
            bool exists=MigrationKit.Exists(path);
            MigrationKit.Require(exists==before || (Pending!="" && exists==after),"Unexpected boot files. Check the current installation.");
            if (exists) MigrationKit.Require(new FileInfo(path).Length==kit.Payload[i].Length &&
                (i==2 || MigrationKit.Hash(File.ReadAllBytes(path))==kit.Hashes[i]),"Boot file changed. Update the menu or inspect the paired files first.");
        }
    }
    // Run against the same adapters in the installer and disposable test lab.
    internal ManagedMint Change(MigrationKit kit,ManageAction action,string typed,string dir,string seed,
        BootEntry entry,ushort slot,Inventory.Part esp,Action<string> record,Action prepareImage,Action deleteImage) {
        var target=Next(action,typed);
        CheckFiles(kit,dir,seed,target);
        bool resume=Pending!="" && target.Menu!=Menu;
        entry.CheckSlot(slot,Menu,resume);
        if (action==ManageAction.RemoveMenu) entry.PreferDirectWindows(slot,esp,resume);
        if (Pending=="") record(Record+action);
        prepareImage();
        if (action==ManageAction.RemoveMenu) entry.Remove(slot);
        // Install kernel before menu, remove menu before kernel. Never delete
        // the image while its entry point can still be selected.
        foreach (int i in target.Menu ? new[]{0,1} : new[]{1,0}) {
            string path=Path.Combine(dir,MigrationKit.Names[i]);
            bool needed=target.Menu && (i==1 || target.Image=="Attached");
            if (!MigrationKit.Exists(path)) {
                if (needed) MigrationKit.Create(path,kit.Payload[i]);
            } else if (!needed) {
                MigrationKit.Require(MigrationKit.Hash(File.ReadAllBytes(path))==kit.Hashes[i],"EFI file changed during removal.");
                File.Delete(path);
            }
        }
        target.CheckFiles(kit,dir,seed,target);
        if (action==ManageAction.RestoreMenu) entry.Keep(slot);
        entry.CheckSlot(slot,target.Menu,false);
        if (action==ManageAction.Delete) deleteImage();
        record(target.Record);
        return target;
    }
}

static partial class MigrationRunner {
    const long ImageSize=0;
    static void CheckManagedPc(MigrationKit kit,Inventory pc) {
        string step=Progress(kit);
        MigrationKit.Require(Accepted(kit) && pc.HibernateOff && (step=="" || step=="Completed"),
            "A completed trial, accepted menu and disabled hibernation are required.");
        if (step=="") { kit.Check(pc,false); return; }
        MigrationKit.Require(pc.Admin && !pc.Example && pc.Windows11 && pc.Healthy && pc.SupportedDisk &&
            pc.Volume=="C:" && pc.FileSystem=="NTFS" && pc.Encryption=="Decrypted" && pc.SecureBoot=="Off" &&
            pc.Sector==512 && pc.Parts.Count==6 && pc.OS==2 && pc.Parts[0].Number==1 &&
            pc.Parts[0].SystemPartition && pc.Parts[0].Type==Inventory.Esp && pc.Parts[3].Type==Inventory.Recovery &&
            pc.Parts[2].Start+pc.Parts[2].Size==pc.Parts[3].Start,"Unsupported post-migration layout or Windows state.");
    }
    public static ManagedMint Management(MigrationKit kit) {
        using (var key=Registry.LocalMachine.OpenSubKey(kit.Journal)) {
            MigrationKit.Require(key!=null,"Missing management record.");
            return new ManagedMint((string)key.GetValue("Management","Attached|on|"));
        }
    }
    static void OnlyPair(MigrationKit kit) {
        using (var root=Registry.LocalMachine.OpenSubKey(@"SOFTWARE\Unsplit\Migration"))
            ManagedMint.CheckSingle(kit,root.GetSubKeyNames(),Directory.GetDirectories(@"C:\","Unsplit-*"));
    }
    // Delete by the exclusively held, rechecked handle. Never reopen the
    // validated filename for deletion or follow a final reparse point.
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern SafeFileHandle CreateFile(string name,uint access,uint share,IntPtr security,uint creation,uint flags,IntPtr template);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool SetFileInformationByHandle(SafeFileHandle file,int kind,ref int info,uint size);
    static void DeletePairedImage(MigrationKit kit,string path) {
        if (!MigrationKit.Exists(path)) return; // Interrupted after deletion and before journal commit.
        using (var handle=CreateFile(path,0x80010000,0,IntPtr.Zero,3,0x00200000,IntPtr.Zero)) {
            if (handle.IsInvalid) throw new System.ComponentModel.Win32Exception();
            using (var file=new FileStream(handle,FileAccess.Read)) {
                kit.CheckImage(file,ImageSize);
                MigrationKit.Require(kit.Receipts(kit.Folder)==CopyState.Returned,"Mint session changed.");
                int remove=1;
                if (!SetFileInformationByHandle(handle,4,ref remove,4)) throw new System.ComponentModel.Win32Exception();
            }
        }
        MigrationKit.Require(!MigrationKit.Exists(path),"Deletion has not completed. Review the image.");
    }
    public static ManagedMint Manage(MigrationKit kit,ManagedMint shown,ManageAction action,string typed,
        string backup,CancellationToken stop,IProgress<int> progress) {
        using (var mutex=new Mutex(false,@"Global\UnsplitMigration")) {
            if (!mutex.WaitOne(0)) throw new IOException("Another migration is running.");
            try {
                Ac();
                var pc=Inventory.Scan();
                CheckManagedPc(kit,pc);
                OnlyPair(kit);
                int slot=Slot(kit);
                var state=Management(kit);
                MigrationKit.Require(slot>=0 && shown.Record==state.Record,"Management state changed. Refresh before continuing.");
                state.Next(action,typed);
                string image=Path.Combine(kit.Folder,"mint.ext4");
                MigrationKit.Require(!MigrationKit.Exists(kit.Folder+".arm") && kit.Receipts(kit.Folder)==CopyState.Returned,
                    "A clean shutdown and the paired migration records are required.");
                bool present=MigrationKit.Exists(image);
                if (present) {
                    MigrationKit.Require((state.Image!="Deleted" || action==ManageAction.Reattach) &&
                        kit.Inspect(kit.Folder)==CopyState.Returned,"Unexpected or unclosed Mint image.");
                } else MigrationKit.Require(state.Image=="Deleted" || state.Pending=="Delete","Paired Mint image is missing.");
                bool import=action==ManageAction.Reattach && !present;
                if (import) {
                    MigrationKit.Require(backup!=null && Path.IsPathRooted(backup) && !backup.StartsWith(@"\\") &&
                        Path.GetExtension(backup).Equals(".ext4",StringComparison.OrdinalIgnoreCase) &&
                        backup.IndexOf(':',2)<0 && MigrationKit.Exists(backup),"Choose a trusted local .ext4 export.");
                    MigrationKit.Require(pc.Free>=170*LinuxUsage.GiB,Inventory.Fit(pc.Free,170*LinuxUsage.GiB));
                    using (var source=File.OpenRead(backup)) kit.CheckImage(source,ImageSize);
                }
                var esp=pc.Parts[0];
                var entry=new BootEntry(new WindowsUefi(),BootEntry.Encode(esp.Id,esp.Start,esp.Size));
                ManagedMint result=null;
                using (var key=Registry.LocalMachine.OpenSubKey(kit.Journal,true)) {
                    MigrationKit.Require((string)key.GetValue("MenuHash","")==kit.Hashes[1],"Update the boot menu first.");
                    string binding=esp.Id.ToString("D");
                    MigrationKit.Require((string)key.GetValue("ManagedESP",binding)==binding,"System partition changed.");
                    Esp(esp.Id,dir=>{
                        result=state.Change(kit,action,typed,dir,MigrationKit.SeedMenu,entry,(ushort)slot,esp,
                            value=>{key.SetValue("ManagedESP",binding); key.SetValue("Management",value); key.Flush();},
                            ()=>{
                                if (import) {
                                    using (var source=File.OpenRead(backup)) {
                                        kit.CheckImage(source,ImageSize);
                                        MintMedia.CopyImage(source,image,stop,progress,true).GetAwaiter().GetResult();
                                    }
                                    MigrationKit.Require(kit.Inspect(kit.Folder)==CopyState.Returned,"Check the restored image.");
                                    Ac();
                                }
                            },()=>DeletePairedImage(kit,image));
                    },false);
                }
                return result;
            } finally { mutex.ReleaseMutex(); }
        }
    }
}
