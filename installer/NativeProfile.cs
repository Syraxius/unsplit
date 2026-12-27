using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

// Secure Boot conversions never use NativeSetup.Install or its unsigned menu.
// A request identifies four non-secret files for an independent builder.
sealed class NativeProfile {
    internal readonly NativeImage Image;
    internal readonly bool Encrypted,Recurring;
    internal readonly MintMenu Menu;
    internal readonly Guid RecoveryId;
    readonly Guid host,esp;
    readonly Dictionary<string,byte[]> files;
    static void Check(bool yes,string error) {NativeImage.Check(yes,error);}
    internal static string Request(NativeImage image,Guid host,Guid esp,bool encrypted,bool recurring=false,Guid recovery=default(Guid)) {
        Check(encrypted || recovery==Guid.Empty,"Invalid recovery pairing.");
        Check(!encrypted || !recurring,"Encrypted installs require a one-time switch.");
        Check(host!=Guid.Empty && esp!=Guid.Empty && host!=esp && image.Id!=host.ToString("D") &&
            image.Id!=esp.ToString("D"),"Invalid disk pairing.");
        return "Native-Switch-1\n"+host.ToString("D")+"\n"+esp.ToString("D")+"\n"+
            (recovery!=Guid.Empty?"recovery-"+recovery.ToString("N"):encrypted?"tpm":recurring?"menu":"plain")+"\n"+MigrationKit.Hash(image.Manifest)+"\n";
    }
    internal NativeProfile(Dictionary<string,byte[]> assets) {
        files=assets;
        Image=new NativeImage(files["manifest"]);
        string text=Encoding.ASCII.GetString(files["pair"]);
        var fields=text.Split('\n');
        Check(fields.Length==6 && Guid.TryParseExact(fields[1],"D",out host) &&
            Guid.TryParseExact(fields[2],"D",out esp),"Invalid signed installation.");
        if(fields[3].StartsWith("recovery-",StringComparison.Ordinal))
            Check(Guid.TryParseExact(fields[3].Substring(9),"N",out RecoveryId) && RecoveryId!=Guid.Empty,
                "Invalid recovery key ID.");
        Encrypted=fields[3]=="tpm" || RecoveryId!=Guid.Empty;
        Recurring=fields[3]=="menu";
        Check(text==Request(Image,host,esp,Encrypted,Recurring,RecoveryId),"This signature belongs to another installation.");
        if(Recurring)Menu=new MintMenu(esp,host,Image,files);
    }
    internal static Guid PairingId(Inventory pc) {
        return pc.WindowsSku>0 && !pc.HasExternalKey && pc.RecoveryIds.Length==1 ? pc.RecoveryIds[0] : Guid.Empty;
    }
    internal static bool Supports(Inventory pc,bool encrypted,Guid recovery=default(Guid)) {
        if(!pc.HibernationEnabled.HasValue || pc.SecureBoot!="On")return false;
        if(!encrypted)return recovery==Guid.Empty && ProtectedSetup.Accepts(pc,false);
        return pc.Encryption=="BitLocker protected" && pc.HasRecoveryPassword && pc.HasTpmProtector &&
            pc.ActiveTpm2 && pc.UsesXts && (recovery==Guid.Empty ? pc.HasExternalKey :
                pc.WindowsSku>0 && pc.RecoveryIds.Length==1 && pc.RecoveryIds[0]==recovery);
    }
    static Inventory.Part Platform(Inventory pc,bool encrypted,Guid recovery) {
        NativeImage.CheckStorage(pc);
        Check(Supports(pc,encrypted,recovery),"Check Secure Boot and Windows power settings. Encrypted startup needs active XTS protection, TPM 2.0 and a matching recovery or startup key.");
        WindowsUefi.RequireSecureBoot(new WindowsUefi());
        return pc.Parts.Single(p=>p.Type==Inventory.Esp && p.SystemPartition);
    }
    static void RequirePower() {
        Check(SystemInformation.PowerStatus.PowerLineStatus==PowerLineStatus.Online,"Connect AC power.");
    }
    internal static NativeImage Stage(Inventory pc,string[] args) {
        OwnerTrial.RequireConsole();
        RequirePower();
        bool encrypted=pc.Encryption=="BitLocker protected";
        Guid recovery=encrypted?PairingId(pc):Guid.Empty;
        var system=Platform(pc,encrypted,recovery);
        Check(BootProfile.ValidDigest(args[3]) &&
            Regex.IsMatch(args[4],@"\A(import-[a-f0-9]{32}|vm-[a-z0-9_]{8})\z"),"Invalid source.");
        string stage=NativeSetup.Stage(args[1]);
        var image=NativeImage.Read(stage);
        string path=image.Folder;
        Check(MigrationKit.Hash(image.Manifest)==args[2] && !MigrationKit.Exists(path),"The image changed or is already installed.");
        bool menu=!encrypted && pc.HibernateOff && !MigrationKit.Exists(@"C:\hiberfil.sys");
        string request=Request(image,pc.Parts[pc.OS].Id,system.Id,encrypted,menu,recovery);
        var kernel=NativeImage.SizeOf(stage+@"\kernel",63L<<20);
        var init=NativeImage.SizeOf(stage+@"\ramdisk",128L<<20);
        long ceiling=NativeImage.Ceiling(pc.Parts[pc.OS].Size);
        Check(ceiling>=image.Size && pc.Free>=43*NativeImage.GiB+image.Size+init+kernel+(ceiling-image.Size)/32,
            "Leave more free space for Linux and the Windows reserve.");
        image.CheckRoot(stage+@"\system.raw");
        if(!Brand.Ask("Prepare for signing?",
            "Unsplit will save "+image.Title+" and its startup files on C:. You’ll need a reviewed, signed profile to boot it. The boot order stays unchanged.",
            "Prepare",false,"No signing key or recovery password is needed at this step."))throw new OperationCanceledException();
        NativeSetup.PrivateDir(path,false);
        try {
            string disk=path+@"\system.raw";
            NativeImage.Copy(stage+@"\system.raw",disk,image.Hash,image.Size,true);
            Check((File.GetAttributes(disk)&FileAttributes.SparseFile)!=0 &&
                new DriveInfo(@"C:\").AvailableFreeSpace>=43*NativeImage.GiB+init+kernel+(ceiling-image.Size)/32,
                "Check sparse storage and the Windows free-space reserve.");
            image.CheckRoot(disk);
            NativeImage.Copy(stage+@"\kernel",path+@"\kernel",image.Kernel,kernel);
            NativeImage.Copy(stage+@"\ramdisk",path+@"\ramdisk",image.Ramdisk,init);
            MigrationKit.Create(path+@"\manifest",image.Manifest);
            MigrationKit.Create(path+@"\request",Encoding.ASCII.GetBytes(request));
            if(menu)MigrationKit.Create(path+@"\closed",MintMenu.Initial(image));
            MigrationKit.Create(path+@"\complete",Encoding.ASCII.GetBytes(image.Token+"\n"));
            NativeSetup.CheckMarkers(image,path);
            Check(MigrationKit.Matches(path+@"\request",request) &&
                NativeImage.Read(path).Manifest.SequenceEqual(image.Manifest),"Signing request readback failed.");
            NativeSetup.PublishIndex(path,image.Title,image.Size/NativeImage.GiB,args[3]);
            return image;
        } catch {
            foreach(string file in new[]{"listing","complete","closed","request","manifest","kernel","ramdisk","system.raw"})
                File.Delete(Path.Combine(path,file));
            Directory.Delete(path,false);
            throw;
        }
    }
    static readonly string[] PendingFiles={"listing","complete","closed","request","manifest","kernel","ramdisk","system.raw"};
    static void CheckPending(NativeImage image) {
        string folder=image.Folder;
        NativeSetup.Owned(folder);
        NativeSetup.KnownFiles(folder,PendingFiles);
        NativeSetup.CheckMarkers(image,folder);
        Check(NativeImage.Read(folder).Manifest.SequenceEqual(image.Manifest) && MigrationKit.Exists(folder+@"\request"),
            "The pending installation changed.");
        if(MigrationKit.Exists(folder+@"\closed"))
            Check(MigrationKit.Matches(folder+@"\closed",Encoding.ASCII.GetString(MintMenu.Initial(image))),
                "There is a shutdown record for this system. Preserve the installation.");
        foreach(string id in BootProfile.Registered()) {
            var saved=BootProfile.Load(id);
            Check(saved.Native==null || saved.Build!=image.Token,"A signed profile already uses this installation.");
        }
    }
    internal static void DeletePending(NativeImage image) {
        CheckPending(image);
        if(!NativeSetup.ConfirmDelete(image.Title,"Delete this installation and its signing request? Original partitions and ISO files will stay intact.\n"+image.Folder))
            throw new OperationCanceledException();
        OwnerTrial.RequireConsole();
        CheckPending(image);
        foreach(string file in PendingFiles.Reverse())File.Delete(Path.Combine(image.Folder,file));
        Directory.Delete(image.Folder,false);
    }
    internal Inventory.Part RecoveryLayout(Inventory pc) {
        NativeImage.CheckLayout(pc);
        var system=pc.Parts.Single(p=>p.Type==Inventory.Esp && p.SystemPartition);
        Check(Recurring && system.Id==esp && pc.Parts[pc.OS].Id==host,"The Windows or EFI partition changed.");
        return system;
    }
    internal void Run(string action) {
        var pc=Inventory.Scan();
        // Firmware-only rollback must remain available after an interrupted
        // Linux shutdown, low disk space or a change in Windows power policy.
        if(Recurring && (action=="windows" || action=="cancel-boot")) {
            RequirePower();
            Menu.RunNative(action,pc,RecoveryLayout(pc));
            return;
        }
        var system=Platform(pc,Encrypted,RecoveryId);
        Check(system.Id==esp && pc.Parts[pc.OS].Id==host,"The Windows or EFI partition changed.");
        string folder=Image.Folder;
        NativeSetup.Owned(folder);
        Check(MigrationKit.Matches(folder+@"\request",Request(Image,host,esp,Encrypted,Recurring,RecoveryId)) &&
            NativeImage.Read(folder).Manifest.SequenceEqual(Image.Manifest),"The signed profile does not match the pending installation.");
        NativeSetup.CheckMarkers(Image,folder);
        Image.CheckRoot(folder+@"\system.raw",NativeImage.Ceiling(pc.Parts[pc.OS].Size));
        if(Recurring) {
            if(action!="status" && action!="check" && action!="verify" && action!="inspect")RequirePower();
            Menu.RunNative(action,pc,system);
            return;
        }
        var runner=new ProtectedSetup(host,MigrationKit.Hash(Image.Manifest),MigrationKit.Hash(files["shim.efi"]),
            MigrationKit.Hash(files["direct.efi"]),Encrypted,esp,MigrationKit.Hash(files["menu.efi"]),true,RecoveryId);
        if(action=="status" || action=="verify") {
            bool closed=runner.CheckReturn(Image,null,action=="verify")!=null;
            Check(closed || action!="verify","No signed return yet. Start Linux once from this profile.");
            ProfilePrompt.WriteLine(closed?"The Linux and EFI shutdown records match.":"The signed files match this installation.");
            return;
        }
        RequirePower();
        if(action=="cancel-boot") {
            runner.Cancel(Image);
            ProfilePrompt.WriteLine("The one-time switch is canceled.");
            return;
        }
        bool boot=action=="boot";
        string operation=boot?"queue":action=="install"?"enroll":action;
        Check(boot || operation!="queue" && OwnerTrial.Handles(operation),"Unsupported signed startup action.");
        if(OwnerTrial.ApprovalOperation(operation,pc,system,folder,new Guid(Image.Id),files["owner.der"],
            files["manager.efi"],files["shim.efi"]))return;
        Check(boot,"Invalid boot operation.");
        OwnerRequest.RequireIdle(new WindowsUefi.ShimRequests(new WindowsUefi()));
        runner.Queue(Image,files["shim.efi"],files["direct.efi"],files["menu.efi"]);
        ProfilePrompt.WriteLine("Choose Restart in Windows now. Windows Boot Manager remains first after this one boot.");
    }
}

// Reuse the signed menu, trial and firmware transaction. Generic installations
// do not use the legacy Mint directory, driver store or archive operation.
sealed partial class MintMenu {
    static string BuildId(NativeImage image) { return MigrationKit.Hash(image.Manifest).Substring(0,32); }
    internal static byte[] Initial(NativeImage image) {
        return Encoding.ASCII.GetBytes("Unsplit-Initial-1 "+image.Id+" "+BuildId(image)+"\n");
    }
    internal MintMenu(Guid esp,Guid host,NativeImage image,Dictionary<string,byte[]> assets)
        :base(esp.ToString("D"),host.ToString("D"),image.Id,image.Token,image.Release,
            MigrationKit.Hash(assets["direct.efi"]).Substring(0,32),"Unsplit Secure Boot",
            assets["shim.efi"],assets["menu.efi"],assets["direct.efi"],assets["manager.efi"],image) {
        Build=BuildId(image);
        Seed=MigrationKit.Hash(Initial(image));
        dir=image.Folder;
        cert=assets["owner.der"];
        initial=new Dictionary<string,byte[]> {
            {"menu.env",Encoding.ASCII.GetBytes(Block("us_mode=remember\nus_default=windows\nus_delay=5\n"))},
            {"last.env",Encoding.ASCII.GetBytes(Block("us_last=linux\n"))},
            {"closed.dat",Encoding.ASCII.GetBytes(Seed+"\n")} };
    }
    internal void PrepareNative(string efi,bool write,long free) {
        long required=RemainingSpaceNeeded(efi,cert)+Missing(State(efi),initial)+(1L<<20);
        Require(free>=required,"Insufficient EFI space. Keep at least 24 MiB free.");
        if(!write)return;
        Publish(State(efi),initial);
        Stage(efi,free);
        Verify(efi);
    }
    internal void RunNative(string action,Inventory pc,Inventory.Part esp) {
        var nv=new WindowsUefi();
        var entry=Entry(nv,esp,pc.Sector);
        var pending=new WindowsUefi.ShimRequests(nv);
        if(action=="windows") {
            WindowsFirst(nv,esp,pc.Sector);
            ProfilePrompt.WriteLine("Windows Boot Manager is first. Linux and its owner key are preserved.");
            return;
        }
        if(action=="cancel-boot") {
            Cancel(nv,esp,pc.Sector);
            ProfilePrompt.WriteLine("Checked for and canceled only this menu’s one-time boot.");
            return;
        }
        if(action=="remove" || action=="cancel-remove" || action=="cancel-enroll") {
            if(action=="remove") {
                entry.RequireWindowsDefault(esp,pc.Sector);
                Existing(entry);
            }
            OwnerTrial.ApprovalOperation(action,pc,esp,dir,Image,cert,files["mmx64.efi"],files["shimx64.efi"]);
            return;
        }
        Require(pc.HibernateOff && !MigrationKit.Exists(@"C:\hiberfil.sys"),
            "This menu needs Windows hibernation and Fast Startup off. Keep Windows first if your settings changed.");
        if(action=="status")return;
        OwnerRequest.RequireIdle(pending);
        if(action=="inspect") {
            var slots=Enumerable.Range(256,256).Select(i=>(ushort)i).Where(entry.Registered).ToArray();
            Require(slots.Length==1 && entry.IsFirst(slots[0]) && nv.Read("BootNext")==null,
                "The signed menu is not first or a one-time boot is pending.");
            MigrationRunner.WithEsp(Esp,efi=>{CheckFat(efi);InspectReturn(efi,dir);});
            ProfilePrompt.WriteLine("The signed menu is first. Startup files and both shutdown records match.");
            return;
        }
        bool verified=action=="verify" || action=="activate";
        bool prepare=action=="install" || action=="check" || action=="try";
        Require(verified || prepare || action=="retry","Unknown signed menu action.");
        entry.RequireWindowsDefault(esp,pc.Sector);
        Existing(entry);
        Receipt(dir,verified);
        if(action!="verify" && action!="check") {
            RestartRequest.CheckUpdates();
            new OwnerJournal(dir,Windows,Esp,Image,cert).Reconcile(pending,nv);
        }
        MigrationRunner.WithEsp(Esp,efi=>{
            CheckFat(efi);
            if(prepare)PrepareNative(efi,action!="check",Free(efi));
            if(action=="check")return;
            if(action=="retry")Rearm(efi,dir);
            CheckReady(efi,dir,verified);
            if(action=="activate")Promote(nv,esp,efi,dir,pc.Sector);
        });
        if(action=="check")ProfilePrompt.WriteLine("The startup files, Windows boot path and available space passed.");
        else if(action=="install")
            OwnerTrial.ApprovalOperation("enroll",pc,esp,dir,Image,cert,files["mmx64.efi"],files["shimx64.efi"]);
        else if(verified)ProfilePrompt.WriteLine(action=="activate"?
            "Unsplit Secure Boot is first. Windows Boot Manager remains available.":"Both shutdown records match.");
        else {
            QueueVerified(nv,esp,pc.Sector);
            ProfilePrompt.WriteLine("Restart normally. After testing Linux, restart into Windows and choose Verify and activate.");
        }
    }
}
