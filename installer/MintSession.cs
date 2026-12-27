// Optional single-PC Windows installer for one approved Secure Boot image.
// It never changes BootOrder, turns off protection or writes partition tables.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Management;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
#if SIGNED_PROFILES
using Console=ProfilePrompt;
using ProtectedTrial=BootProfile;
#endif
using System.Windows.Forms;

sealed class MintSession {
    readonly MintSlot slot;
    readonly byte[] cert;
    readonly string state,store,dir,report,layout,reviewedReturn,stageFrom;
    readonly Dictionary<string,byte[]> modules=new Dictionary<string,byte[]>();
    static byte[] Get(string name) { return ProtectedTrial.Resource(name); }
    static string Text(string name) { return Encoding.ASCII.GetString(Get(name)); }
    static void Need(bool ok,string message) { MintSlot.Require(ok,message); }
    const string Reason="unmount child filesystem (exit 32)\n";
    static bool Has(string name) {
#if SIGNED_PROFILES
        return BootProfile.Has(name);
#else
        return typeof(MintSession).Assembly.GetManifestResourceNames().Contains(name);
#endif
    }
    internal MintSession() {
        slot=new MintSlot(Text("pair"),Get("shim.efi"),Get("menu.efi"),Get("direct.efi"),Get("manager.efi"));
        cert=Get("owner.der");
        layout=Text("layout");
        report=Text("reviewed");
        if(Has("reviewed-return")) {
            reviewedReturn=Text("reviewed-return");
            Need(Regex.IsMatch(reviewedReturn,@"\A[a-f0-9]{64}\z"),"Invalid reviewed return digest.");
        }
        if(Has("stage-from")) {
            stageFrom=Text("stage-from");
            Need(reviewedReturn==null && slot.BitLocker && ValidSource(slot,stageFrom),
                "Invalid staging source. Keep the current installation.");
        }
        Need(Regex.IsMatch(report,@"\Astop09-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\.txt\z"),
            "Unexpected reviewed report name.");
        dir=@"C:\Unsplit-"+slot.Token;
        state=@"C:\UnsplitSession-"+slot.Build;
        store=@"C:\UnsplitDrivers-"+slot.Build;
        foreach(var name in new[]{"nvidia.ko","nvidia-drm.ko","nvidia-modeset.ko","nvidia-peermem.ko","nvidia-uvm.ko"})
            modules.Add(name,Get(name));
        var sums=String.Concat(modules.OrderBy(p=>p.Key,StringComparer.Ordinal).Select(
            p=>MigrationKit.Hash(p.Value)+"  "+p.Key+"\n"));
        Need(Text("driver-sums")==sums,"Driver file verification failed.");
    }
    static void Private(string path) {
        if(!MigrationKit.Exists(path))NativeSetup.PrivateDir(path,false);
        NativeSetup.Owned(path);
    }
    internal static void Incident(string folder,string reviewed,bool archive) {
        var original=Path.Combine(folder,reviewed);
        var saved=Path.Combine(folder,"reviewed-"+reviewed);
        var reports=Directory.EnumerateFileSystemEntries(folder).Select(Path.GetFileName)
            .Where(f=>f.StartsWith("stop09-",StringComparison.OrdinalIgnoreCase)).ToArray();
        if(reports.Length==0 && MigrationKit.Matches(saved,Reason))return;
        Need(reports.SequenceEqual(new[]{reviewed}) && MigrationKit.Matches(original,Reason) &&
            !MigrationKit.Exists(saved),"Review the previous shutdown. No new report can be cleared here.");
        if(archive) {
            File.Move(original,saved);
            Need(MigrationKit.Matches(saved,Reason),"Could not preserve the reviewed shutdown report.");
        }
    }
    internal static void CheckNoSwitch(string folder,bool cancel=false) {
        Need(MigrationKit.Exists(folder) &&
            new[]{"restart.req","switch"}.All(f=>!MigrationKit.Exists(Path.Combine(folder,f))) &&
            (cancel || !MigrationKit.Exists(Path.Combine(folder,"mint-request"))),
            "A switch is pending. Check Windows and Mint before continuing.");
    }
    static void CheckIdle(string folder,MintSlot target,bool cancel=false) {
        CheckNoSwitch(folder,cancel);
        Need(MigrationKit.Matches(Path.Combine(folder,"complete"),target.Token+"\n") &&
            !MigrationKit.Exists(Path.Combine(folder,"active09")),"Check the previous Mint session first.");
    }
    void CheckRecords() {
        CheckIdle(dir,slot);
        Incident(dir,report,false);
        var closed=Path.Combine(dir,"closed");
        Need(MigrationKit.Exists(closed) && new FileInfo(closed).Length<=256,"Missing Mint shutdown receipt.");
    }
    // The Windows-side ticket survives Linux consuming mint-request. Only
    // the exact receipt for this request can authorize a subsequent boot.
    internal static string ReturnCode(MintSlot slot,string folder,string ticket,Func<string> read) {
        var closed=Path.Combine(folder,"closed");
        if(!MigrationKit.Exists(ticket)) {
            Need(MigrationKit.Matches(closed,slot.Image.ToString("D")+"\n"),"Missing Windows session ticket.");
            return null;
        }
        Need(!MigrationKit.Exists(ticket+".returned"),"This session was retired to the read-only preview.");
        string request=slot.Validate(ReadTicket(ticket));
        Need(MigrationKit.Matches(closed,"mint-checked "+request),"The last request did not close. Check Mint offline.");
        string code=read();
        slot.SessionReceipt(folder,code);
        return code;
    }
    void StageDrivers() {
        Private(store);
        MintBootFiles.Missing(store,modules);
        foreach(var pair in modules) {
            var path=Path.Combine(store,pair.Key);
            if(!MigrationKit.Exists(path))MigrationKit.Create(path,pair.Value);
        }
        Need(MintBootFiles.Missing(store,modules)==0,"Missing signed driver files.");
    }
    static void Confirm(string word) {
        Console.WriteLine("Type "+word+" to continue.");
        Need(Console.ReadLine()==word,"Canceled.");
    }
    internal static string FirstBootHelp(MintSlot target) {
        if(!target.BitLocker)return null;
        return target.RecoveryId==Guid.Empty ?
            "Connect the registered startup USB for initial TPM enrollment only." :
            "Match the recovery key ID at the local Linux pairing screen. Only enter the 48 digits there. Esc cancels pairing.";
    }
    // A recovery protector authorizes the whole Windows volume. No password
    // field, saved consent or command-line override in this Windows helper.
    internal static Form RecoveryConsent(MintSlot target,bool install) {
        return RecoveryConsent(target.RecoveryId,install,"Mint");
    }
    internal static Form RecoveryConsent(Guid recoveryId,bool install,string os) {
        Need(recoveryId!=Guid.Empty,"Expected a recovery pairing.");
        var form=Brand.Window("Use encrypted Windows storage?",530,"Experimental");
        var intro=Brand.Paragraph(form,install ?
            "Unsplit will request local approval for the signed "+os+" startup files. Windows stays first in the boot order." :
            "Unsplit will request one "+os+" boot. Pairing lets this PC’s TPM unlock the Windows drive for this signed Linux build.",
            30,142,590);
        var risk=Brand.Paragraph(form,
            "Untested on a Windows 11 Home system drive. Linux administrators can read and change all Windows files. An update or key change could block startup. A failed write could cause data loss.",
            30,intro.Bottom+12,590,14,Brand.Rust);
        var id=Brand.Block(form,30,risk.Bottom+18,590,82,Brand.Page,true);
        Brand.Text(id,"Match this key ID with your recovery copy",16,9,558,25,14,true);
        Brand.Text(id,recoveryId.ToString("D").ToUpperInvariant(),16,37,558,30).Font=Brand.MonoFace;
        var hint=Brand.Paragraph(form,"Keep the 48 digits private. Never enter them in the Windows app.",30,id.Bottom+12,590,14,Brand.Muted);
        var backup=new CheckBox { Text="I verified my backup and can access the matching recovery key offline.",
            TabIndex=1,UseMnemonic=false,AutoSize=false };
        var allow=new CheckBox { Text="I accept the risks and allow this experimental step.",TabIndex=2,UseMnemonic=false };
        form.Controls.AddRange(new Control[]{backup,allow});
        backup.SetBounds(30,hint.Bottom+12,590,36);
        allow.SetBounds(30,backup.Bottom,590,36);
        form.ClientSize=new System.Drawing.Size(650,allow.Bottom+20+84);
        Brand.Dismiss(form);
        var proceed=Brand.Button(form,install?"Stage boot files":"Boot "+os+" once",388,form.ClientSize.Height-63,232,null,Brand.Style.Primary);
        proceed.TabIndex=3;
        proceed.Enabled=false;
        proceed.DialogResult=DialogResult.OK;
        EventHandler update=delegate {proceed.Enabled=backup.Checked && allow.Checked;};
        backup.CheckedChanged+=update;
        allow.CheckedChanged+=update;
        return form;
    }
    void ConfirmChange(string action) {
        if(slot.RecoveryId==Guid.Empty) { Confirm(action);return; }
        Need(action=="install" || action=="boot","Unknown protected operation.");
        OwnerTrial.RequireConsole();
        using(var form=RecoveryConsent(slot,action=="install"))
            Need(form.ShowDialog()==DialogResult.OK,"Canceled. No change requested.");
        OwnerTrial.RequireConsole();
    }
    // Same local provider as Repair-Volume -DriveLetter C -Scan. Require a
    // synchronous, clean result. Never request a repair or accept a queued job.
    internal static bool CleanScan(object result,object output,object job) {
        return result is uint && (uint)result==0 && output is uint &&
            ((uint)output==0 || (uint)output==4) && job==null;
    }
    static bool ScanWindows() {
        Console.WriteLine("Checking the Windows drive. This may take several minutes.");
        using(var query=new ManagementObjectSearcher(@"root\Microsoft\Windows\Storage",
            "SELECT * FROM MSFT_Volume WHERE DriveLetter='C'"))
        using(var volumes=query.Get()) {
            Need(volumes.Count==1,"Cannot identify the Windows volume.");
            using(var volume=volumes.Cast<ManagementObject>().Single())
            using(var args=volume.GetMethodParameters("Repair")) {
                Need(volume["FileSystem"] as string=="NTFS","Expected NTFS on C.");
                args["Scan"]=true;
                args["OfflineScanAndFix"]=args["SpotFix"]=args["RunAsJob"]=false;
                using(var response=volume.InvokeMethod("Repair",args,null))
                    return response!=null && CleanScan(response["ReturnValue"],response["Output"],response["CreatedStorageJob"]);
            }
        }
    }
    // Device Encryption can be available on Home even when Windows rejects
    // manual protector setup (0x8031005A). Check before requesting a MOK.
    // Existing protected volumes still qualify on the actual protector set.
    internal static string HomeWarning(MintSlot target,Inventory pc) {
        if(!target.BitLocker || target.RecoveryId!=Guid.Empty || !pc.WindowsHome || pc.HasExternalKey ||
            (pc.Encryption!="Decrypted" && pc.Encryption!="BitLocker protected"))return null;
        return "Windows Home Device Encryption alone does not provide the separate startup key this Mint build needs. "+
            "Leave encryption settings unchanged. Enrolling a Secure Boot key cannot supply that startup key.";
    }
    void CheckPlatform(Inventory pc,WindowsUefi nv,WindowsUefi.ShimRequests requests,
                       bool staging=false,bool withdrawing=false) {
        WindowsUefi.RequireSecureBoot(nv);
        // Owner approval can precede encryption. It never arms a Linux boot.
        if(!withdrawing && !(staging && slot.BitLocker && slot.RecoveryId==Guid.Empty && ProtectedSetup.Accepts(pc,false)) &&
                !slot.AcceptsHost(pc))
            throw new InvalidDataException(slot.RecoveryId!=Guid.Empty ? slot.RecoveryProblem(pc) : slot.BitLocker ?
                "Require active XTS BitLocker, a Windows TPM protector, recovery password and a separate startup key." :
                "Keep Secure Boot enabled. This build needs decrypted Windows.");
        slot.Entry(nv,pc.Parts[0],512).RequireWindowsDefault(pc.Parts[0],512);
        OwnerRequest.RequireIdle(requests);
    }
    bool CheckStorage(Inventory pc) {
        NativeImage.CheckStorage(pc);
        Need(pc.HibernateOff && !MigrationKit.Exists(@"C:\hiberfil.sys"),"Turn off hibernation and Fast Startup first.");
        CheckRecords();
        return MintImageAccess.Check(dir,slot.Image,false);
    }
    void CheckModules() {
        NativeSetup.Owned(store);
        Need(MintBootFiles.Missing(store,modules)==0,"Check the signed driver files.");
    }
    static bool ValidSource(MintSlot target,string pin) {
        return pin!=null && Regex.IsMatch(pin,@"\A(?!0{32}:)[a-f0-9]{32}:[a-f0-9]{64}\z") &&
            pin.Substring(0,32)!=target.Build;
    }
    // Inspect one completed, independently reviewed session. No request,
    // receipt or ticket from that session can authorize the protected boot.
    internal static void CheckSource(MintSlot target,Inventory pc,string pin,string folder,string report,
                                     string destination,Func<string,string> previousState) {
        Need(target.BitLocker && (target.RecoveryId==Guid.Empty ? ProtectedSetup.Accepts(pc,false) :
            target.AcceptsHost(pc)) && ValidSource(target,pin),
            "Staging beside Mint requires the paired build and matching Windows protection.");
        foreach(string name in new[]{"last-request","last-request.prior","last-request.returned",
                                     "last-request.legacy","startup.sha256"})
            Need(!MigrationKit.Exists(Path.Combine(destination,name)),"The new build already has session records.");
        string build=pin.Substring(0,32);
        string ticket=Path.Combine(previousState(build),"last-request");
        Reviewed(folder,ticket,target,report,pin.Substring(33),build);
    }
    void CheckSource(Inventory pc) {
        if(MigrationKit.Exists(state))NativeSetup.Owned(state);
        CheckSource(slot,pc,stageFrom,dir,report,state,build=>{
            string path=@"C:\UnsplitSession-"+build;
            NativeSetup.Owned(path);
            return path;
        });
    }
    internal void Run(string action) {
        MintBootFiles.RequireAsus();
        var pc=Inventory.Scan();
        slot.CheckDisk(pc,layout);
        var esp=pc.Parts[0];
        var nv=new WindowsUefi();
        var requests=new WindowsUefi.ShimRequests(nv);
        var journal=new OwnerJournal(state,slot.Windows,slot.Esp,slot.Image,cert);
        var ticket=Path.Combine(state,"last-request");
        if(action=="cancel-boot") {
            NativeSetup.Owned(state);
            MintImageAccess.Check(dir,slot.Image,false);
            slot.Cancel(nv,esp,512);
            CancelPending(dir,ticket,slot,report);
            Console.WriteLine("Canceled the matching Mint selection. No shutdown receipt was created.");
            return;
        }
        if(action.StartsWith("cancel-",StringComparison.Ordinal)) {
            NativeSetup.Owned(state);
            OwnerTrial.ApprovalOperation(action,pc,esp,state,slot.Image,cert,Get("manager.efi"),Get("shim.efi"));
            return;
        }
        string warning=HomeWarning(slot,pc);
        if(warning!=null && (action=="install" || action=="check-stage" || action=="boot" || action=="checked-boot"))
            throw new InvalidDataException(warning);
        if(warning!=null && action=="status")Console.WriteLine(warning);
        CheckPlatform(pc,nv,requests,action=="install" || action=="check-stage" || action=="status",
            action=="remove" || action=="cleanup");
        if(action=="remove" || action=="cleanup") {
            NativeSetup.Owned(state);
            if(action=="remove") {
                // Withdrawing this key must remain possible after a crash.
                // The Windows-first check above also excludes any BootNext.
                CheckNoSwitch(dir);
                OwnerTrial.ApprovalOperation(action,pc,esp,state,slot.Image,cert,Get("manager.efi"),Get("shim.efi"));
                return;
            }
            CheckRecords();
            if(stageFrom!=null && !MigrationKit.Exists(ticket) &&
                    !MigrationKit.Matches(Path.Combine(dir,"closed"),slot.Image+"\n"))
                CheckSource(pc);
            else Need(MigrationKit.Matches(Path.Combine(dir,"closed"),slot.Image+"\n") &&
                MigrationKit.Matches(Path.Combine(dir,report),Reason) &&
                (!MigrationKit.Exists(ticket) || MigrationKit.Matches(ticket+".returned",
                    "mint-checked "+slot.Validate(ReadTicket(ticket)))),
                "Cancel the selection or restore the preview before cleaning up this build.");
            Console.WriteLine("Confirm only after verifying removal of this build's owner certificate.");
            Confirm("withdrawn");
            journal.Reconcile(requests,nv);
            MigrationRunner.WithEsp(slot.Esp,efi=>{
                slot.CheckSeal(efi,state,false,false);
                slot.Cleanup(nv,esp,cert,efi);
            });
            if(MigrationKit.Exists(store)) {
                NativeSetup.Owned(store);
                MintBootFiles.Missing(store,modules);
                foreach(var name in modules.Keys)File.Delete(Path.Combine(store,name));
                Directory.Delete(store,false);
            }
            Console.WriteLine("Removed the matched startup files. Mint, restricted access and records were preserved.");
            return;
        }
        bool restricted=CheckStorage(pc);
        Console.WriteLine("Paired ASUS, Secure Boot, Windows first, NTFS and Mint header checked.");
        if(slot.BitLocker) {
            Console.WriteLine("Keep a verified Windows recovery key offline. Linux administrators will have access to Windows data.");
            if(warning==null && !slot.AcceptsHost(pc))Console.WriteLine("Staging only. Protected Linux boots are blocked until Windows encryption and protectors are ready.");
        }
        if(action=="install")Console.WriteLine("EFI free bytes "+pc.EfiFree+". New installation requires "+slot.SpaceNeeded+".");
        Console.WriteLine(restricted?"Mint image access restricted.":"Installation will restrict the Mint image to SYSTEM and Administrators.");
        if(action=="status") {
            Console.WriteLine("Local install and boot also check Windows Update. No changes requested.");
            return;
        }
        if(action=="check-stage" || (action=="install" && stageFrom!=null)) {
            Need(restricted,"Existing Mint access must already be restricted.");
            CheckSource(pc);
            Console.WriteLine("Verified the existing Mint session. Its files and receipt will stay in place.");
            if(action=="check-stage") {
                Console.WriteLine("EFI free bytes "+pc.EfiFree+". Fresh installation requires "+slot.SpaceNeeded+".");
                return;
            }
        }
        if(action!="check-return")RestartRequest.CheckUpdates();
        if(action=="install") {
            if(MigrationKit.Exists(state))NativeSetup.Owned(state);
            if(stageFrom==null)Need(!MigrationKit.Exists(ticket) && !MigrationKit.Exists(ticket+".prior") &&
                MigrationKit.Matches(Path.Combine(dir,"closed"),slot.Image+"\n") &&
                MigrationKit.Matches(Path.Combine(dir,report),Reason),"Check the existing Mint session first.");
            MigrationRunner.WithEsp(slot.Esp,efi=>Need(
                new DriveInfo(Path.GetPathRoot(efi)).AvailableFreeSpace>=slot.RemainingSpaceNeeded(efi,cert),
                "Leave at least 24 MiB on the EFI partition after staging."));
            Console.WriteLine("Install signed Mint alongside Windows. Keep Windows first. Only this PC is supported.");
            Console.WriteLine("This stages the drivers and boot files. The image access restriction stays after removal.");
            ConfirmChange("install");
            if(slot.RecoveryId!=Guid.Empty) {
                pc=Inventory.Scan();
                slot.CheckDisk(pc,layout);
                CheckPlatform(pc,nv,requests);
                CheckStorage(pc);
                RestartRequest.CheckUpdates();
            }
            if(stageFrom!=null)CheckSource(pc);
            Private(state);
            if(stageFrom==null)MintImageAccess.Check(dir,slot.Image,true);
            else Need(MintImageAccess.Check(dir,slot.Image,false),"Mint permissions changed.");
            StageDrivers();
            MigrationRunner.WithEsp(slot.Esp,efi=>{
                slot.Stage(efi,new DriveInfo(Path.GetPathRoot(efi)).AvailableFreeSpace);
                slot.Verify(efi);
            });
            if(stageFrom!=null || slot.RecoveryId!=Guid.Empty) {
                var current=Inventory.Scan();
                slot.CheckDisk(current,layout);
                CheckPlatform(current,nv,requests,true);
                Need(CheckStorage(current),"Mint permissions changed.");
                if(stageFrom!=null)CheckSource(current);
            }
            OwnerTrial.ApprovalOperation("enroll",pc,esp,state,slot.Image,cert,Get("manager.efi"),Get("shim.efi"));
            return;
        }
        Need(restricted,"Install the signed session first.");
        NativeSetup.Owned(state);
        if(action=="restore-preview") {
            Console.WriteLine("This permanently retires writable boots for this build. It does not undo file changes.");
            Console.WriteLine("Only after independent offline checks of Windows and Mint passed. Keep all records.");
            if(slot.BitLocker)Console.WriteLine("The previous preview needs decrypted Windows. This leaves BitLocker and its protectors unchanged.");
            Confirm("preview");
            if(slot.BitLocker && !MigrationKit.Exists(Path.Combine(state,"startup.sha256"))) {
                Need(ReturnCode(slot,dir,ticket,()=>{
                    Console.WriteLine("Enter the 16 characters displayed when Mint finished closing.");
                    return Console.ReadLine();
                })!=null,"Missing protected session.");
                MigrationRunner.WithEsp(slot.Esp,efi=>slot.CheckSeal(efi,state,true,true));
            }
            RestorePreview(dir,ticket,slot,report);
            Console.WriteLine("Read-only preview records restored.");
            return;
        }
        CheckModules();
        if(action=="checked-boot" || action=="check-return") {
            bool boot=action=="checked-boot";
            Console.WriteLine("The previous shutdown display is unverified. This checks current disk health.");
            if(boot) {
                Console.WriteLine("Mint will check ext4 before writing. Keep power connected. Windows stays first.");
                ConfirmChange("boot");
            }
            Rescan(dir,ticket,slot,report,reviewedReturn,ScanWindows,()=>{
                var current=Inventory.Scan();
                slot.CheckDisk(current,layout);
                CheckPlatform(current,nv,requests);
                NativeSetup.Owned(state);
                CheckModules();
                if(boot) {
                    RestartRequest.CheckUpdates();
                    journal.Reconcile(requests,nv);
                    MigrationRunner.WithEsp(slot.Esp,efi=>{
                        slot.CheckSeal(efi,state,true,true);
                        slot.Verify(efi);
                    });
                }
                Need(CheckStorage(current),"Mint permissions changed.");
            },boot?(Action)(()=>slot.QueueVerified(nv,esp,512)):null);
            Console.WriteLine(boot?"Restart normally. Photograph the next shutdown code.":
                "Windows scan clean. The reviewed Mint receipt matches. No boot requested.");
            return;
        }
        string code=ReturnCode(slot,dir,ticket,()=>{
            Console.WriteLine("Enter the 16 characters displayed when Mint finished closing.");
            return Console.ReadLine();
        });
        if(action=="verify") {
            Need(code!=null,"No persistent Mint session yet.");
            if(slot.BitLocker)MigrationRunner.WithEsp(slot.Esp,efi=>slot.CheckSeal(efi,state,true,false));
            Console.WriteLine("The shutdown display matches the checked image and the last Windows request.");
            return;
        }
        Need(action=="boot","Unknown operation.");
        Console.WriteLine("After owner approval only. Mint will save changes. Keep power connected.");
        if(slot.BitLocker && code==null)Console.WriteLine(FirstBootHelp(slot));
        Console.WriteLine("The first boot archives the reviewed shutdown report. Photograph the shutdown code on return.");
        ConfirmChange("boot");
        if(slot.RecoveryId!=Guid.Empty)RestartRequest.CheckUpdates();
        journal.Reconcile(requests,nv);
        MigrationRunner.WithEsp(slot.Esp,efi=>{
            slot.CheckSeal(efi,state,code!=null,true);
            slot.Verify(efi);
        });
        var ready=Inventory.Scan();
        slot.CheckDisk(ready,layout);
        CheckPlatform(ready,nv,requests);
        Need(CheckStorage(ready),"Mint permissions changed.");
        CheckRecords();
        Need(MintImageAccess.Check(dir,slot.Image,false),"Mint permissions changed.");
        Prepare(dir,ticket,slot,report,code,()=>slot.QueueVerified(nv,esp,512));
        Console.WriteLine("Restart normally. Windows remains first after this selection.");
    }
    internal static void Prepare(string folder,string ticket,MintSlot slot,string report,string code,Action queue) {
        CheckIdle(folder,slot);
        Need(!MigrationKit.Exists(ticket+".returned"),"This session has been retired.");
        string legacy=ticket+".legacy";
        if(code==null) {
            string original=Path.Combine(folder,"closed");
            Need(!MigrationKit.Exists(ticket) && !MigrationKit.Exists(ticket+".prior") &&
                MigrationKit.Matches(original,slot.Image+"\n"),"Unexpected initial receipt.");
            if(!MigrationKit.Exists(legacy))RestartRequest.PublishRecord(legacy,File.ReadAllBytes(original));
        }
        Need(MigrationKit.Matches(legacy,slot.Image+"\n"),"Missing original preview receipt.");
        Incident(folder,report,true);
        Arm(folder,ticket,slot,code,queue);
    }
    internal static void Arm(string folder,string ticket,MintSlot slot,string code,Action queue) {
        string saved=slot.SessionReceipt(folder,code);
        Rotate(ticket,slot,saved,code!=null);
        slot.ArmSession(folder,code,queue,data=>RestartRequest.PublishRecord(ticket,data));
    }
    static void Rotate(string ticket,MintSlot slot,string saved,bool repeat) {
        var prior=ticket+".prior";
        if(repeat) {
            Need(MigrationKit.Matches(ticket,saved.Substring("mint-checked ".Length)),"Windows receipt changed.");
            if(MigrationKit.Exists(prior)) {
                string old="mint-checked "+slot.Validate(ReadTicket(prior));
                Need(saved.EndsWith(" "+MigrationKit.Hash(Encoding.ASCII.GetBytes(old))+"\n",StringComparison.Ordinal),
                    "The prior ticket does not match this session.");
                File.Delete(prior);
            }
            File.Move(ticket,prior);
        } else Need(!MigrationKit.Exists(ticket) && !MigrationKit.Exists(prior),"Unexpected prior session.");
    }
    static string Reviewed(string folder,string ticket,MintSlot slot,string report,string digest,string sourceBuild=null) {
        CheckIdle(folder,slot);
        MintSlot.CheckMarkers(folder);
        Incident(folder,report,false);
        Need(digest!=null && !MigrationKit.Exists(ticket+".returned") &&
            MigrationKit.Matches(ticket+".legacy",slot.Image+"\n"),"Missing reviewed return or retired session.");
        string build=sourceBuild??slot.Build;
        string request=slot.ValidateForBuild(ReadTicket(ticket),build);
        string receipt="mint-checked "+request;
        // Keep the old link available on cancellation, even after rotation.
        string prior=ticket+".prior",backup=ticket+".unwitnessed-"+digest+".prior";
        string source=MigrationKit.Exists(prior)?prior:backup;
        string previous=MigrationKit.Exists(source)?
            "mint-checked "+slot.ValidateForBuild(ReadTicket(source),build):slot.Image+"\n";
        Need(request.EndsWith(" "+MigrationKit.Hash(Encoding.ASCII.GetBytes(previous))+"\n",StringComparison.Ordinal) &&
            MigrationKit.Matches(ticket,request) && MigrationKit.Matches(Path.Combine(folder,"closed"),receipt) &&
            MigrationKit.Hash(Encoding.ASCII.GetBytes(receipt))==digest,"The reviewed Mint record does not match.");
        return receipt;
    }
    internal static void Rescan(string folder,string ticket,MintSlot slot,string report,string digest,
                                Func<bool> scan,Action recheck,Action queue) {
        string saved=Reviewed(folder,ticket,slot,report,digest);
        Need(scan(),"The Windows scan did not return a clean result. Stay in Windows.");
        recheck();
        Need(Reviewed(folder,ticket,slot,report,digest)==saved,"The Mint receipt changed during the scan.");
        if(queue==null)return;
        // Preserve the exact unwitnessed receipt even after the next session
        // replaces closed. It never counts as a witnessed final NTFS close.
        string archive=ticket+".unwitnessed-"+digest;
        if(!MigrationKit.Exists(archive))RestartRequest.PublishRecord(archive,Encoding.ASCII.GetBytes(saved));
        Need(MigrationKit.Matches(archive,saved),"Review the saved Mint record.");
        if(MigrationKit.Exists(ticket+".prior")) {
            string prior=slot.Validate(ReadTicket(ticket+".prior"));
            if(!MigrationKit.Exists(archive+".prior"))
                RestartRequest.PublishRecord(archive+".prior",Encoding.ASCII.GetBytes(prior));
            Need(MigrationKit.Matches(archive+".prior",prior),"Review the saved prior ticket.");
        }
        Rotate(ticket,slot,saved,true);
        slot.ArmReviewed(folder,digest,queue,data=>RestartRequest.PublishRecord(ticket,data));
    }
    static string ReadTicket(string path) {
        Need(MigrationKit.Exists(path) && new FileInfo(path).Length<=256,"Invalid Windows session ticket.");
        return Encoding.ASCII.GetString(File.ReadAllBytes(path));
    }
    static void RestoreIncident(string folder,string report,MintSlot slot) {
        CheckIdle(folder,slot);
        Incident(folder,report,false);
        Need(MigrationKit.Matches(Path.Combine(folder,"closed"),slot.Image+"\n"),"Unexpected preview receipt.");
        var original=Path.Combine(folder,report);
        if(!MigrationKit.Exists(original))File.Move(Path.Combine(folder,"reviewed-"+report),original);
        Need(MigrationKit.Matches(original,Reason),"Could not restore the original shutdown report.");
    }
    // Recovery is one-way. Keep the current record and ticket for diagnosis.
    // Reinstating the exact saved preview receipt cannot authorize a fresh write.
    // The signed preview itself checks ext4 offline before its read-only mount.
    internal static void RestorePreview(string folder,string ticket,MintSlot slot,string report) {
        CheckIdle(folder,slot);
        Incident(folder,report,false);
        string expected="mint-checked "+slot.Validate(ReadTicket(ticket));
        string closed=Path.Combine(folder,"closed"),returned=ticket+".returned",legacy=ticket+".legacy";
        Need(MigrationKit.Matches(legacy,slot.Image+"\n"),"Missing original preview receipt.");
        if(MigrationKit.Matches(closed,expected)) {
            MintSlot.CheckMarkers(folder);
            if(!MigrationKit.Exists(returned))RestartRequest.PublishRecord(returned,File.ReadAllBytes(closed));
            Need(MigrationKit.Matches(returned,expected),"Unexpected saved session receipt.");
            string temp=ticket+".restore-"+Guid.NewGuid().ToString("N");
            RestartRequest.PublishRecord(temp,File.ReadAllBytes(legacy));
            Need(MigrationKit.Matches(temp,slot.Image+"\n") && MigrationKit.Matches(closed,expected),
                "The shutdown record changed.");
            File.Replace(temp,closed,null);
        }
        Need(MigrationKit.Matches(returned,expected),"No matching completed session to restore.");
        RestoreIncident(folder,report,slot);
    }
    internal static void CancelPending(string folder,string ticket,MintSlot slot,string report) {
        CheckIdle(folder,slot,true);
        Incident(folder,report,false);
        Need(!MigrationKit.Exists(ticket+".returned"),"This session has been retired.");
        string path=Path.Combine(folder,"mint-request");
        string prior=ticket+".prior";
        string closed=Path.Combine(folder,"closed");
        bool pending=MigrationKit.Exists(path);
        if(!pending && !MigrationKit.Exists(ticket) && !MigrationKit.Exists(prior)) {
            RestoreIncident(folder,report,slot);
            return;
        }
        MintSlot.CheckMarkers(folder);
        if(MigrationKit.Exists(ticket)) {
            string current=slot.Validate(ReadTicket(ticket));
            if(!pending && MigrationKit.Matches(closed,"mint-checked "+current))return;
            Need(!pending || MigrationKit.Matches(path,current),"Review the interrupted request.");
        } else Need(!pending,"A different switch is pending.");
        string saved=MigrationKit.Exists(prior)?"mint-checked "+slot.Validate(ReadTicket(prior)):slot.Image.ToString("D")+"\n";
        Need(MigrationKit.Matches(closed,saved),"The previous receipt changed.");
        if(pending)slot.Revoke(folder,()=>{});
        if(MigrationKit.Exists(ticket))File.Delete(ticket);
        if(MigrationKit.Exists(prior))File.Move(prior,ticket);
        else RestoreIncident(folder,report,slot);
    }
#if !SIGNED_PROFILES
    [STAThread]
    public static int Main(string[] args) {
        try {
            Need(args.Length==1 && new[]{"check-kit","check-stage","status","install","boot","verify","remove","checked-boot","check-return",
                "cancel-boot","cancel-enroll","cancel-remove","cleanup","restore-preview"}.Contains(args[0]),"Choose a signed Mint operation.");
            var kit=new MintSession();
            if(kit.slot.RecoveryId!=Guid.Empty)
                Console.WriteLine("Experimental Device Encryption pairing. Windows Home system-drive boot is untested.");
            Console.WriteLine("Signed Mint owner SHA-256 "+MigrationKit.Hash(kit.cert));
            if(args[0]=="check-kit")return 0;
            if(args[0]=="checked-boot" || args[0]=="check-return")
                Need(kit.reviewedReturn!=null,"This kit has no independently reviewed return.");
            if(args[0]!="status" && args[0]!="check-return" && args[0]!="check-stage")OwnerTrial.RequireConsole();
            using(var gate=new Mutex(false,@"Global\UnsplitMigration")) {
                try { Need(gate.WaitOne(0),"Another operation is active."); }
                catch(AbandonedMutexException) { }
                try { kit.Run(args[0]); } finally { gate.ReleaseMutex(); }
            }
            return 0;
        } catch(Exception error) { Console.Error.WriteLine(error.Message);return 1; }
    }
#endif
}
