using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Management;
using System.Text;
using System.Text.RegularExpressions;

// Only immutable files and temporary boot selection are shared. A preview
// has no persistent boot receipt, activation or retirement operations.
abstract class MintBootFiles {
    internal readonly Guid Esp, Windows, Image;
    internal readonly string Token, Release, Id;
    readonly string Label;
    protected readonly Dictionary<string,byte[]> files;
    internal virtual string Folder { get { return "Unsplit-"+Id; } }
    protected MintBootFiles(string esp,string part,string image,string token,string release,string id,
                            string label,byte[] shim,byte[] menu,byte[] linux,byte[] manager,NativeImage native=null) {
        Require((native!=null ? native.Id==image && native.Token==token && native.Release==release :
            Regex.IsMatch(token,@"\A[0-9a-f]{64}\z") &&
            Regex.IsMatch(release,@"\A[0-9]{1,2}\.[0-9]{1,3}\.[0-9]{1,3}-[0-9]{1,5}-generic\z")) &&
            id==MigrationKit.Hash(linux).Substring(0,32),"Unexpected signed Mint version.");
        Esp=Guid.ParseExact(esp,"D"); Windows=Guid.ParseExact(part,"D"); Image=Guid.ParseExact(image,"D");
        var ids=new[]{Esp,Windows,Image};
        Require(!ids.Contains(Guid.Empty) && ids.Distinct().Count()==3,"Invalid disk pairing.");
        Token=token; Release=release; Id=id; Label=label;
        files=new Dictionary<string,byte[]> { {"shimx64.efi",shim},{"grubx64.efi",menu},
            {"linux.efi",linux},{"mmx64.efi",manager} };
        Require(files.Values.All(b=>b.Length>0 && b.Length<=(native!=null && b==linux?200:64)*1024*1024),"Invalid boot file size.");
    }
    internal static void Require(bool ok,string message) { if(!ok)throw new InvalidDataException(message); }
    internal BootEntry Entry(IUefi nv,Inventory.Part esp,long sector) {
        Require(esp.Id==Esp,"Wrong EFI partition.");
        return new BootEntry(nv,BootEntry.EncodePath(Esp,esp.Start,esp.Size,Label,
            @"\EFI\"+Folder+@"\shimx64.efi",checked((uint)esp.Number),sector));
    }
    // Only previously approved files are eligible for resumption or retirement.
    internal static long Missing(string dir,Dictionary<string,byte[]> approved) {
        long missing=approved.Values.Sum(x=>x.LongLength);
        if(MigrationKit.Exists(dir)) {
            foreach(var path in Directory.GetFileSystemEntries(dir)) {
                byte[] expected;
                Require(approved.TryGetValue(Path.GetFileName(path),out expected) &&
                    MigrationKit.Exists(path) && new FileInfo(path).Length==expected.Length &&
                    File.ReadAllBytes(path).SequenceEqual(expected),"Unexpected EFI contents. Preserve this directory.");
                missing-=expected.Length;
            }
        }
        return missing;
    }
    internal void Verify(string efi) {
        Require(Missing(Path.Combine(efi,Folder),files)==0,"Incomplete Mint version. Stage it first.");
    }
    internal void Stage(string efi,long free,Action<string,byte[]> write=null) {
        var dir=Path.Combine(efi,Folder);
        long missing=Missing(dir,files);
        if(missing==0)return;
        Require(free>=missing+(24L<<20),"Keep at least 24 MiB free on the EFI partition.");
        Directory.CreateDirectory(dir);
        // Publish the entry point last. An interrupted build has no armed slot.
        foreach(string name in new[]{"linux.efi","grubx64.efi","mmx64.efi","shimx64.efi"}) {
            string path=Path.Combine(dir,name);
            if(!MigrationKit.Exists(path))(write??MigrationKit.Create)(path,files[name]);
        }
        Verify(efi);
    }

    internal ushort? Existing(BootEntry entry) {
        var matches=Enumerable.Range(256,256).Select(n=>(ushort)n).Where(entry.Matches).ToArray();
        Require(matches.Length<=1 && (matches.Length==0 || !entry.Registered(matches[0])),
            "Check the temporary boot entry. A permanent or duplicate entry exists.");
        return matches.Length==0?(ushort?)null:matches[0];
    }
    internal void Queue(IUefi nv,Inventory.Part esp,long sector,string efi) {
        Verify(efi);
        QueueVerified(nv,esp,sector);
    }
    internal void QueueVerified(IUefi nv,Inventory.Part esp,long sector) {
        var entry=Entry(nv,esp,sector);
        entry.RequireWindowsDefault(esp,sector);
        ushort slot=Existing(entry)??entry.Allocate();
        try { entry.QueueFromWindows(slot,esp,sector); }
        catch {
            entry.CancelOwnedNext(slot);
            throw;
        }
    }
    internal static string Layout(Inventory pc) {
        var result=new StringBuilder(pc.DiskId.ToString("D")+"\n");
        foreach(var part in pc.Parts) {
            Require(part.Start%512==0 && part.Size%512==0,"Unexpected sector alignment.");
            result.AppendFormat(System.Globalization.CultureInfo.InvariantCulture,"{0} {1} {2} {3}\n",
                part.Start/512,part.Size/512,part.Number==4?"replacement":part.Id.ToString("D"),part.Type);
        }
        return MigrationKit.Hash(Encoding.ASCII.GetBytes(result.ToString()));
    }
    internal void CheckDisk(Inventory pc,string layout) {
        Require(pc.Admin && !pc.Example && pc.Windows11 && pc.Volume=="C:" && pc.SupportedDisk &&
            pc.Sector==512 && pc.Parts.Count==6 && pc.OS==2 && pc.Parts[0].SystemPartition &&
            pc.Parts[0].Type==Inventory.Esp && pc.Parts[0].Id==Esp && pc.Parts[2].Id==Windows &&
            pc.Parts[2].Type==Inventory.Data && pc.Parts[3].Type==Inventory.Recovery &&
            pc.Parts.Select((p,i)=>p.Number==i+1).All(b=>b) && Layout(pc)==layout,
            "Run as administrator on the paired ASUS disk only.");
    }
    internal static void RequireAsus() {
        using(var query=new ManagementObjectSearcher("SELECT Model FROM Win32_ComputerSystem"))
        using(var hosts=query.Get()) {
            Require(hosts.Count==1 && hosts.Cast<ManagementObject>().Single()["Model"] as string==
                "ROG Zephyrus M16 GU604VI","Expected the ASUS GU604VI.");
        }
    }
    internal void Cleanup(IUefi nv,Inventory.Part esp,byte[] cert,string efi) {
        var menu=Entry(nv,esp,512);
        var owner=OwnerTrial.Entry(nv,esp,512,cert);
        var entries=new[]{menu,owner};
        var names=new[]{Folder,OwnerTrial.Folder(cert)};
        var approved=new[]{files,new Dictionary<string,byte[]> {
            {"shimx64.efi",files["shimx64.efi"]},{"mmx64.efi",files["mmx64.efi"]} }};
        Action check=()=>{
            menu.RequireWindowsDefault(esp,512);
            byte[] order=nv.Read("BootOrder");
            for(int i=0;i<order.Length;i+=2) {
                var bytes=nv.Read("Boot"+BitConverter.ToUInt16(order,i).ToString("X4"));
                Require(bytes!=null && names.All(name=>Encoding.Unicode.GetString(bytes).IndexOf(
                    @"\EFI\"+name+@"\",StringComparison.OrdinalIgnoreCase)<0),
                    "A permanent firmware entry is missing or refers to this build. Check boot settings.");
            }
            for(int i=0;i<2;i++)Missing(Path.Combine(efi,names[i]),approved[i]);
        };
        check();
        var slots=entries.Select(Existing).ToArray();
        for(int i=0;i<2;i++) {
            if(slots[i].HasValue)entries[i].RetireTransient(slots[i].Value,esp,512);
            string dir=Path.Combine(efi,names[i]);
            foreach(var name in new[]{"shimx64.efi","grubx64.efi","linux.efi","mmx64.efi","startup.cred"}) {
                if(!approved[i].ContainsKey(name))continue;
                string path=Path.Combine(dir,name);
                if(!MigrationKit.Exists(path))continue;
                check();
                File.Delete(path);
            }
            if(MigrationKit.Exists(dir))Directory.Delete(dir,false);
        }
    }
    internal long SpaceNeeded { get { return (24L<<20)+files.Values.Sum(f=>f.LongLength)+
        files["shimx64.efi"].Length+files["mmx64.efi"].Length; } }
    internal long RemainingSpaceNeeded(string efi,byte[] cert) {
        var approval=new Dictionary<string,byte[]> {{"shimx64.efi",files["shimx64.efi"]},
            {"mmx64.efi",files["mmx64.efi"]}};
        return (24L<<20)+Missing(Path.Combine(efi,Folder),files)+
            Missing(Path.Combine(efi,OwnerTrial.Folder(cert)),approval);
    }
    internal void Cancel(IUefi nv,Inventory.Part esp,long sector) {
        var entry=Entry(nv,esp,sector);
        ushort? slot=Existing(entry);
        if(slot.HasValue)entry.CancelOwnedNext(slot.Value);
    }
}

// A trusted Windows kit contains two signed, immutable Mint builds.
sealed class MintSlot : MintBootFiles {
    internal readonly string Build;
    internal readonly bool BitLocker;
    internal readonly Guid RecoveryId;
    const string RecoveryVersion="Mint-Recovery-1:";
    internal override string Folder { get { return BitLocker ? "Unsplit-"+Build : base.Folder; } }
    static string[] Parse(string metadata) {
        var lines=metadata.Split('\n');
        Require(lines.Length==9 && (lines[0]=="Mint-2" || lines[0]=="Mint-BitLocker-1" ||
            Regex.IsMatch(lines[0],@"\AMint-Recovery-1:(?!0{32})[0-9a-f]{32}\z")) && lines[8]=="" &&
            Regex.IsMatch(lines[6],@"\A[0-9a-f]{32}\z") && Guid.ParseExact(lines[6],"N")!=Guid.Empty,
            "Unexpected signed Mint version.");
        return lines;
    }
    internal MintSlot(string metadata,byte[] shim,byte[] menu,byte[] linux,byte[] manager)
        :this(Parse(metadata),shim,menu,linux,manager) {}
    MintSlot(string[] lines,byte[] shim,byte[] menu,byte[] linux,byte[] manager)
        :base(lines[1],lines[2],lines[3],lines[4],lines[5],lines[7],"Unsplit Mint "+lines[5],shim,menu,linux,manager) {
        Build=lines[6];
        BitLocker=lines[0]!="Mint-2";
        if(lines[0].StartsWith(RecoveryVersion,StringComparison.Ordinal))
            RecoveryId=Guid.ParseExact(lines[0].Substring(RecoveryVersion.Length),"N");
    }
    internal bool AcceptsHost(Inventory pc) {
        if(!BitLocker)return ProtectedSetup.Accepts(pc,false);
        if(RecoveryId==Guid.Empty)return pc.HasTpmProtector && pc.HasRecoveryPassword &&
            pc.UsesXts && ProtectedSetup.Accepts(pc,true);
        return RecoveryProblem(pc)==null;
    }
    internal string RecoveryProblem(Inventory pc) {
        Require(RecoveryId!=Guid.Empty,"This kit uses a different enrollment method.");
        if(pc.WindowsSku<=0)return "Windows edition could not be confirmed.";
        if(pc.SecureBoot!="On")return "Secure Boot must be active for this signed build.";
        if(pc.Encryption!="BitLocker protected" || !pc.UsesXts)
            return "This kit needs C: already fully encrypted with XTS and protection on. Leave Windows settings unchanged.";
        if(!pc.HasTpmProtector || !pc.ActiveTpm2)
            return "Could not confirm an active TPM 2.0 and a Windows TPM protector. Do not reset the TPM.";
        if(!pc.HasRecoveryPassword || !pc.RecoveryIds.Contains(RecoveryId))
            return "The paired recovery key ID is missing. Check your offline copy. Rotated keys need a new signed build.";
        // Home Device Encryption normally has one numerical protector.
        // Registration alone cannot tell us which of several passwords was
        // typed at the console. Refuse an ambiguous Home pairing.
        if(pc.WindowsHome && pc.RecoveryIds.Length!=1)
            return "Multiple Windows Home recovery keys found. Keep them all. This build cannot distinguish them during pairing.";
        return null;
    }
    // Only pin a newly sealed credential after the corresponding Mint return
    // has been checked. A corrupt blob cannot silently trigger re-enrollment.
    internal void CheckSeal(string efi,string state,bool witnessed,bool remember) {
        if(!BitLocker)return;
        var path=Path.Combine(efi,Folder,"startup.cred");
        string record=Path.Combine(state,"startup.sha256");
        bool known=MigrationKit.Exists(record);
        if(!known && !witnessed) {
            Require(!MigrationKit.Exists(path),"Unexpected enrollment. Check the previous Mint boot.");
            return;
        }
        Require(MigrationKit.Exists(path) && new FileInfo(path).Length>0 &&
            new FileInfo(path).Length<=131072,"Missing or invalid sealed startup credential.");
        var data=File.ReadAllBytes(path);
        var digest=MigrationKit.Hash(data)+"\n";
        if(known)Require(MigrationKit.Matches(record,digest),"The sealed startup credential changed.");
        files["startup.cred"]=data;
        Verify(efi);
        if(!known && remember)RestartRequest.PublishRecord(record,Encoding.ASCII.GetBytes(digest));
    }
    internal void Pair(MintSlot other) {
        Require(!BitLocker && !other.BitLocker && Esp==other.Esp && Windows==other.Windows && Image==other.Image &&
            Token==other.Token && Id!=other.Id && Release!=other.Release && Build!=other.Build &&
            files["shimx64.efi"].SequenceEqual(other.files["shimx64.efi"]) &&
            files["mmx64.efi"].SequenceEqual(other.files["mmx64.efi"]),"Unrelated or duplicate Mint versions.");
    }
    static string ReadRecord(string path) {
        Require(MigrationKit.Exists(path) && new FileInfo(path).Length<=256,"Missing or invalid Mint record.");
        return Encoding.ASCII.GetString(File.ReadAllBytes(path));
    }
    string Prefix { get { return "Mint-2 "+Image.ToString("D")+" "+Build+" "; } }
    internal string Validate(string record) {
        return ValidateForBuild(record,Build);
    }
    internal string ValidateForBuild(string record,string build) {
        Require(Regex.IsMatch(build,@"\A[a-f0-9]{32}\z") &&
            Regex.IsMatch(record,@"\AMint-2 "+Image+" "+build+@" (?!0{32} )[a-f0-9]{32} [a-f0-9]{64}\n\z"),
            "The boot record is for another build or image.");
        return record;
    }
    internal static void CheckMarkers(string dir) {
        Require(MigrationKit.Exists(dir) && !MigrationKit.Exists(Path.Combine(dir,"active09")) &&
            !Directory.EnumerateFileSystemEntries(dir).Any(p=>Path.GetFileName(p).StartsWith("stop09-",
            StringComparison.OrdinalIgnoreCase)),"Review the previous Mint shutdown first.");
    }
    internal string Review(string dir,string serial,MintSlot other=null) {
        CheckMarkers(dir);
        Require(!MigrationKit.Exists(Path.Combine(dir,"mint-request")),"Another Mint boot is pending.");
        string closed=ReadRecord(Path.Combine(dir,"closed"));
        // A legacy receipt permits the first supervised trial only. It is
        // never evidence for retiring a fallback.
        if(other!=null) {
            Pair(other);
            if(closed==Image.ToString("D")+"\n" && serial==null)return closed;
        }
        const string tag="mint-checked ";
        Require(closed.StartsWith(tag,StringComparison.Ordinal),"A verified Mint boot is required.");
        string record=closed.Substring(tag.Length);
        var prior=other!=null && record.StartsWith(other.Prefix,StringComparison.Ordinal)?other:this;
        RestartRequest.CheckCapture(prior.Validate(record),serial);
        return closed;
    }
    internal string Request(string receipt) {
        return Prefix+Guid.NewGuid().ToString("N")+" "+MigrationKit.Hash(Encoding.ASCII.GetBytes(receipt))+"\n";
    }
    // A local operator can match a shutdown display to this specific request.
    // This short check never authorizes retirement or substitutes for a serial capture.
    internal string SessionReceipt(string dir,string code) {
        CheckMarkers(dir);
        Require(!MigrationKit.Exists(Path.Combine(dir,"mint-request")),"A Mint request is pending.");
        string prior=ReadRecord(Path.Combine(dir,"closed"));
        if(prior==Image.ToString("D")+"\n" && code==null)return prior;
        const string tag="mint-checked ";
        Require(prior.StartsWith(tag,StringComparison.Ordinal),"Missing signed session receipt.");
        string record=Validate(prior.Substring(tag.Length));
        string expected=MigrationKit.Hash(Encoding.ASCII.GetBytes(record)).Substring(0,16);
        Require(String.Equals(code,expected,StringComparison.OrdinalIgnoreCase),
            "Check the 16 characters shown after the last Mint shutdown.");
        return prior;
    }
    internal void ArmSession(string dir,string code,Action queue,Action<byte[]> save=null) {
        Publish(dir,SessionReceipt(dir,code),queue,save);
    }
    // A recovery kit can name exactly one previously reviewed receipt. It
    // does not supply a display code or a serial capture to any verifier.
    internal void ArmReviewed(string dir,string digest,Action queue,Action<byte[]> save) {
        CheckMarkers(dir);
        string receipt=ReadRecord(Path.Combine(dir,"closed"));
        const string tag="mint-checked ";
        Require(receipt.StartsWith(tag,StringComparison.Ordinal) &&
            MigrationKit.Hash(Encoding.ASCII.GetBytes(receipt))==digest &&
            !MigrationKit.Exists(Path.Combine(dir,"mint-request")),"The reviewed return changed.");
        Validate(receipt.Substring(tag.Length));
        Publish(dir,receipt,queue,save);
    }
    internal void Arm(string dir,string serial,MintSlot other,Action queue) {
        Publish(dir,Review(dir,serial,other),queue);
    }
    void Publish(string dir,string prior,Action queue,Action<byte[]> save=null) {
        string path=Path.Combine(dir,"mint-request");
        var data=Encoding.ASCII.GetBytes(Request(prior));
        if(save!=null)save(data);
        RestartRequest.PublishRecord(path,data);
        Require(MigrationKit.Matches(Path.Combine(dir,"closed"),prior),"Previous shutdown record changed.");
        Require(MigrationKit.Matches(path,Encoding.ASCII.GetString(data)),"Mint request changed before boot.");
        queue(); // Leave an interrupted request for explicit cancellation.
    }
    internal void Revoke(string dir,Action cancel) {
        string path=Path.Combine(dir,"mint-request");
        if(MigrationKit.Exists(path)) {
            CheckMarkers(dir);
            var request=Validate(ReadRecord(path));
            Require(MigrationKit.Matches(path,request),"Mint boot request changed.");
            File.Delete(path);
        }
        cancel();
    }
    internal void Retire(IUefi nv,Inventory.Part esp,long sector,string efi,MintSlot retained,
                         string imageDir,string serial) {
        Pair(retained);
        retained.Review(imageDir,serial);
        retained.Verify(efi);
        string dir=Path.Combine(efi,Folder);
        Missing(dir,files);
        var entry=Entry(nv,esp,sector);
        entry.RequireWindowsDefault(esp,sector);
        ushort? slot=Existing(entry);
        if(slot.HasValue)entry.RetireTransient(slot.Value,esp,sector);
        // Only the exact files in this slot. Keep the other version and the
        // shared approval certificate, even after an interrupted retirement.
        foreach(string name in new[]{"shimx64.efi","grubx64.efi","linux.efi","mmx64.efi"}) {
            var path=Path.Combine(dir,name);
            if(!MigrationKit.Exists(path))continue;
            entry.RequireWindowsDefault(esp,sector);
            Missing(dir,files);
            File.Delete(path);
        }
        if(MigrationKit.Exists(dir))Directory.Delete(dir,false);
        retained.Verify(efi);
    }
}
