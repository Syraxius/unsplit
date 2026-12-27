using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

// Only reviewed profile data or the built-in qualification assets can supply
// these pins. Never accept a boot component from the ISO command line.
internal sealed class ProtectedSetup {
    readonly Guid host;
    readonly string manifestHash, shimHash, ukiHash;
    readonly bool encrypted;
    readonly Guid systemEsp;
    readonly string menuHash;
    readonly bool pairedProof;
    readonly Guid recovery;
    internal ProtectedSetup(Guid host,string manifestHash,string shimHash,string ukiHash,bool encrypted,
            Guid systemEsp=default(Guid),string menuHash=null,bool pairedProof=false,Guid recovery=default(Guid)) {
        if(host==Guid.Empty)throw new InvalidDataException("Missing Windows partition.");
        Require((menuHash==null && systemEsp==Guid.Empty) ||
            (menuHash!=null && systemEsp!=Guid.Empty && systemEsp!=host),"Invalid menu pairing.");
        this.systemEsp=systemEsp;
        this.menuHash=menuHash;
        this.host=host;
        this.manifestHash=manifestHash;
        this.shimHash=shimHash;
        this.ukiHash=ukiHash;
        this.encrypted=encrypted;
        Require(!pairedProof || menuHash!=null,"Final verification needs a paired menu.");
        Require(recovery==Guid.Empty || pairedProof && encrypted,"Recovery pairing requires a protected profile.");
        this.recovery=recovery;
        this.pairedProof=pairedProof;
    }

    internal static bool Accepts(Inventory pc,bool bitlocker) {
        return pc.SecureBoot=="On" && (bitlocker ?
            pc.Encryption=="BitLocker protected" && pc.HasExternalKey : pc.Encryption=="Decrypted");
    }
    static void Require(bool condition,string message) { NativeImage.Check(condition,message); }
    static void Publish(string path,byte[] data,string digest) {
        Require(MigrationKit.Hash(data)==digest,"Unexpected boot file.");
        if(!MigrationKit.Exists(path))MigrationKit.Create(path,data);
        Require(MigrationKit.Exists(path) && new FileInfo(path).Length==data.Length &&
            MigrationKit.Hash(File.ReadAllBytes(path))==digest,"Unrecognized EFI file. Nothing overwritten.");
    }
    static BootEntry Entry(IUefi nv,Inventory.Part esp,long sector,string name) {
        return new BootEntry(nv,BootEntry.EncodePath(esp.Id,esp.Start,esp.Size,"Unsplit Linux",
            @"\EFI\"+name+@"\shimx64.efi",checked((uint)esp.Number),sector));
    }
    internal void Cancel(NativeImage image) {
        var pc=Inventory.Scan();
        NativeImage.CheckStorage(pc);
        var esp=pc.Parts.Single(p=>p.Type==Inventory.Esp && p.SystemPartition);
        Require(pc.Parts[pc.OS].Id==host && (menuHash==null || esp.Id==systemEsp) &&
            MigrationKit.Hash(image.Manifest)==manifestHash,"Unrecognized boot pairing.");
        NativeSetup.Owned(image.Folder);
        Require(MigrationKit.Hash(NativeImage.Read(image.Folder).Manifest)==manifestHash,"Installation changed.");
        NativeSetup.CheckMarkers(image,image.Folder);
        var nv=new WindowsUefi();
        var entry=Entry(nv,esp,pc.Sector,"Unsplit-"+image.Token);
        RestartRequest.Cancel(image.Folder,host,new Guid(image.Id),entry.CancelOwnedNext);
    }
    string Proof(string efi,NativeImage image) {
        return Path.Combine(efi,"Unsplit-"+image.Token,"closed.dat");
    }
    internal static void CheckSeal(string folder,string state,bool witnessed,bool remember) {
        string path=Path.Combine(folder,"startup.cred");
        string record=Path.Combine(state,"startup.sha256");
        bool known=MigrationKit.Exists(record);
        Require(!MigrationKit.Exists(path+".new"),"Incomplete TPM pairing. Keep the original files.");
        if(!known && !witnessed) {
            Require(!MigrationKit.Exists(path),"Unexpected TPM pairing. Verify the previous shutdown.");
            return;
        }
        Require(MigrationKit.Exists(path) && new FileInfo(path).Length>0 && new FileInfo(path).Length<=131072,
            "The sealed startup credential is missing or invalid.");
        string digest=MigrationKit.Hash(File.ReadAllBytes(path))+"\n";
        if(known)Require(MigrationKit.Matches(record,digest),"The sealed startup credential changed.");
        else if(remember)RestartRequest.PublishRecord(record,System.Text.Encoding.ASCII.GetBytes(digest));
    }
    internal string CheckReturn(NativeImage image,string serial=null,bool remember=false) {
        var uuid=new Guid(image.Id);
        if(!pairedProof) {
            RestartRequest.CheckFinalClose(image.Folder,host,uuid,serial);
            return null;
        }
        Require(serial==null,"This profile requires the EFI shutdown record.");
        var previous=RestartRequest.ExpectedProof(image.Folder,host,uuid);
        MigrationRunner.WithEsp(systemEsp,efi=>{
            var path=Proof(efi,image);
            RestartRequest.CheckProof(path,previous);
            if(encrypted)CheckSeal(Path.GetDirectoryName(path),image.Folder,previous!=null,remember);
        });
        return previous;
    }
    internal void Queue(NativeImage image,byte[] shim,byte[] uki,byte[] menu=null,string serial=null) {
        Require(MigrationKit.Hash(image.Manifest)==manifestHash &&
            shim.Length>0 && shim.Length<4*1024*1024 && MigrationKit.Hash(shim)==shimHash &&
            uki.Length>0 && uki.Length<200*1024*1024 && MigrationKit.Hash(uki)==ukiHash &&
            (menu==null ? menuHash==null : menu.Length>0 && menu.Length<32*1024*1024 &&
                MigrationKit.Hash(menu)==menuHash),
            "The approved boot files do not match this installation.");
        var pc=Inventory.Scan();
        NativeImage.CheckStorage(pc);
        bool allowed=Accepts(pc,encrypted) && recovery==Guid.Empty;
#if SIGNED_PROFILES
        if(pairedProof)allowed=NativeProfile.Supports(pc,encrypted,recovery);
#endif
        Require(allowed && pc.Parts[pc.OS].Id==host,
            "Check Secure Boot, the Windows volume and its startup key.");
        NativeSetup.Owned(image.Folder);
        Require(MigrationKit.Hash(NativeImage.Read(image.Folder).Manifest)==manifestHash,
            "The installed Linux image changed.");
        image.CheckRoot(Path.Combine(image.Folder,"system.raw"),NativeImage.Ceiling(pc.Parts[pc.OS].Size));
        NativeSetup.CheckMarkers(image,image.Folder);
        string previous=CheckReturn(image,serial,true);
        Require(!MigrationKit.Exists(Path.Combine(image.Folder,"restart.req")),"A switch is already pending.");
        RestartRequest.CheckUpdates();
        var esp=pc.Parts.Single(p=>p.Type==Inventory.Esp && p.SystemPartition);
        Require(menu==null || esp.Id==systemEsp,"The approved menu belongs to another system partition.");
        var nv=new WindowsUefi();
        var order=nv.Read("BootOrder");
        Require(order!=null && order.Length>=2 && nv.Read("BootNext")==null,"Check the pending firmware boot.");
        // A protected switch has exactly one destination. Keep the firmware's
        // permanent Windows entry and all existing boot manager files intact.
        string name="Unsplit-"+image.Token;
        var entry=Entry(nv,esp,pc.Sector,name);
        entry.RequireWindowsDefault(esp,pc.Sector);
        var slots=Enumerable.Range(256,256).Select(n=>(ushort)n).Where(entry.Matches).ToArray();
        Require(slots.Length<=1,"Ambiguous boot entries.");
        ushort id=slots.Length==0?entry.Allocate():slots[0];
        Require(!entry.Registered(id),"Expected a temporary boot entry.");
        MigrationRunner.WithEsp(esp.Id,efi=>{
            string folder=efi+name;
            var approved=new Dictionary<string,byte[]> {
                {"shimx64.efi",shim},{"grubx64.efi",menu??uki}
            };
            if(menu!=null)approved.Add("linux.efi",uki);
            long required=approved.Values.Sum(b=>b.LongLength);
            bool exists=MigrationKit.Exists(folder);
            if(exists) {
                // Resume an interrupted publication only if every existing
                // component is exactly the one approved for this installation.
                var files=Directory.GetFileSystemEntries(folder);
                Require(files.Length>0 && files.Length<=approved.Count+(encrypted && menu!=null?1:0)+(pairedProof?1:0),"Unexpected EFI folder.");
                foreach(string path in files) {
                    var item=Path.GetFileName(path);
                    if(pairedProof && item=="closed.dat") {
                        RestartRequest.CheckProof(path,previous);
                        continue;
                    }
                    if(encrypted && menu!=null && item=="startup.cred") {
                        Require(MigrationKit.Exists(path) && new FileInfo(path).Length>0 &&
                            new FileInfo(path).Length<=131072,"Unexpected sealed credential.");
                        continue;
                    }
                    Require(approved.ContainsKey(item),"Unexpected EFI component.");
                    var expected=approved[item];
                    Require(MigrationKit.Exists(path) && new FileInfo(path).Length==expected.Length &&
                        File.ReadAllBytes(path).SequenceEqual(expected),"Unrecognized EFI content.");
                    required-=expected.Length;
                }
                Require(File.Exists(folder+@"\shimx64.efi"),"Incomplete EFI folder.");
            }
            Require(new DriveInfo(Path.GetPathRoot(efi)).AvailableFreeSpace>required+(24L<<20),"Insufficient EFI space.");
            if(!exists)Directory.CreateDirectory(folder);
            Publish(folder+@"\shimx64.efi",shim,shimHash);
            if(menu!=null)Publish(folder+@"\linux.efi",uki,ukiHash);
            Publish(folder+@"\grubx64.efi",menu??uki,menuHash??ukiHash);
        });
        Require(nv.Read("BootNext")==null && order.SequenceEqual(nv.Read("BootOrder")),
            "Firmware settings changed. Check Windows Boot Manager.");
        Require(CheckReturn(image,serial)==previous,"The previous shutdown changed.");
#if SIGNED_PROFILES
        if(pairedProof) {
            var latest=Inventory.Scan();
            NativeImage.CheckStorage(latest);
            Require(latest.Parts[latest.OS].Id==host && latest.Parts.Single(p=>p.Type==Inventory.Esp && p.SystemPartition).Id==systemEsp &&
                    NativeProfile.Supports(latest,encrypted,recovery),"Storage or protection changed. Recheck this PC.");
            WindowsUefi.RequireSecureBoot(nv);
        }
#endif
        RestartRequest.Arm(host,new Guid(image.Id),id,()=>{
            if(pairedProof)MigrationRunner.WithEsp(systemEsp,efi=>{
                var path=Proof(efi,image);
                RestartRequest.CheckProof(path,previous);
                byte[] blank=System.Text.Encoding.ASCII.GetBytes(new string('0',64)+"\n");
                if(!MigrationKit.Exists(path))MigrationKit.Create(path,blank);
                else if(previous!=null)using(var handle=new FileStream(path,FileMode.Open,FileAccess.Write,FileShare.None)) {
                    Require(handle.Length==blank.Length,"Invalid EFI shutdown record.");
                    handle.Write(blank,0,blank.Length);
                    handle.Flush(true);
                }
                Require(MigrationKit.Exists(path),"Failed to stage the EFI shutdown record.");
                RestartRequest.CheckProof(path,null);
            });
            entry.QueueFromWindows(id,esp,pc.Sector);
            Require(order.SequenceEqual(nv.Read("BootOrder")),"Check the firmware boot order.");
        },entry.CancelOwnedNext);
    }
}
