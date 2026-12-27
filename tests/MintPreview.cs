// Private, single-machine console tool. The installed Windows program and
// writable Mint trial do not load this class or accept preview metadata.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

sealed class MintPreview : MintBootFiles {
    readonly string incident,layout;
    static byte[] Get(string name) { return ProtectedTrial.Resource(name); }
    static string Text(string name) { return Encoding.ASCII.GetString(Get(name)); }
    static string[] Parse(string data) {
        var f=data.Split('\n');
        Require(f.Length==8 && f[0]=="Preview-1" && f[7]=="" && (f[6]=="none" ||
            Regex.IsMatch(f[6],@"\Astop09-[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}\.txt\z")),
            "Expected one immutable Mint preview.");
        return f;
    }
    internal MintPreview(string metadata,string token,string layout,byte[] shim,byte[] menu,byte[] linux,byte[] manager)
        :this(Parse(metadata),token,layout,shim,menu,linux,manager) {}
    MintPreview(string[] f,string token,string digest,byte[] shim,byte[] menu,byte[] linux,byte[] manager)
        :base(f[1],f[2],f[3],token,f[4],f[5],"Unsplit Mint preview",shim,menu,linux,manager) {
        Require(Regex.IsMatch(digest,@"\A[0-9a-f]{64}\z"),"Invalid disk binding.");
        incident=f[6];
        layout=digest;
    }
    internal void CheckDisk(Inventory pc) { CheckDisk(pc,layout); }
    internal void CheckRecords(string dir) {
        Require(MigrationKit.Exists(dir) &&
            new[]{"active09","mint-request","restart.req","switch"}.All(f=>!MigrationKit.Exists(Path.Combine(dir,f))) &&
            MigrationKit.Matches(Path.Combine(dir,"complete"),Token+"\n") &&
            MigrationKit.Matches(Path.Combine(dir,"closed"),Image.ToString("D")+"\n"),
            "Check Mint session records first.");
        var reports=Directory.EnumerateFileSystemEntries(dir).Select(Path.GetFileName)
            .Where(f=>f.StartsWith("stop09-",StringComparison.OrdinalIgnoreCase)).ToArray();
        Require(incident=="none"?reports.Length==0:
            reports.SequenceEqual(new[]{incident}) &&
            MigrationKit.Matches(Path.Combine(dir,incident),"unmount child filesystem (exit 32)\n"),
            "Review the shutdown report. Nothing was cleared.");
    }
    void CheckImage() {
        var dir=@"C:\Unsplit-"+Token;
        CheckRecords(dir);
        using(var stream=MintMedia.OpenImage(Path.Combine(dir,"mint.ext4"))) {
            Require(stream.Length==882L*LinuxUsage.GiB && LinuxUsage.Image(stream).Capacity==stream.Length,
                "Mint image size changed.");
            var id=new byte[16];
            stream.Position=1024+104;
            Require(stream.Read(id,0,16)==16 && BitConverter.ToString(id).Replace("-","").ToLowerInvariant()==
                Image.ToString("N"),"Wrong Mint image.");
        }
    }
    [STAThread]
    public static int Main(string[] args) {
        try {
            Require(args.Length==1 && new[]{"check-kit","status","enroll","remove","cancel-enroll",
                "cancel-remove","boot","cancel-boot","cleanup"}.Contains(args[0]),"Specify a single Mint preview operation.");
            var kit=new MintPreview(Text("preview"),Text("token"),Text("layout"),Get("shim.efi"),
                Get("menu.efi"),Get("direct.efi"),Get("manager.efi"));
            Console.WriteLine("Mint preview owner SHA-256  "+MigrationKit.Hash(Get("owner.der")));
            if(args[0]=="check-kit")return 0;
            if(args[0]!="status")OwnerTrial.RequireConsole();
            using(var gate=new Mutex(false,@"Global\UnsplitMigration")) {
                try { Require(gate.WaitOne(0),"Another Unsplit operation is active."); }
                catch(AbandonedMutexException) { /* Recheck on-disk records. */ }
                try { kit.Run(args[0]); } finally { gate.ReleaseMutex(); }
            }
            return 0;
        } catch(Exception e) { Console.Error.WriteLine(e.Message);return 1; }
    }
    internal void Prepare(IUefi nv,Inventory.Part esp,Action<Action<string>> mount,
                          Func<string,long> space,Action confirm) {
        mount(efi=>{
            Entry(nv,esp,512).RequireWindowsDefault(esp,512);
            Stage(efi,space(efi));
            Verify(efi);
        });
        // A failing mount, copy, verification or dismount must leave no BootNext.
        confirm();
        WindowsUefi.RequireSecureBoot(nv);
        QueueVerified(nv,esp,512);
    }
    void Run(string action) {
        RequireAsus();
        var pc=Inventory.Scan();
        CheckDisk(pc);
        var esp=pc.Parts[0];
        var nv=new WindowsUefi();
        var cert=Get("owner.der");
        var state=@"C:\UnsplitPreview-"+MigrationKit.Hash(cert).Substring(0,32);
        if(action=="cancel-boot") {
            Cancel(nv,esp,pc.Sector);
            Console.WriteLine("No matching one-time preview remains queued.");
            return;
        }
        if(!action.StartsWith("cancel-",StringComparison.Ordinal)) {
            WindowsUefi.RequireSecureBoot(nv);
            Require(ProtectedSetup.Accepts(pc,false),"Requires Secure Boot on and an unencrypted C:.");
            Entry(nv,esp,pc.Sector).RequireWindowsDefault(esp,pc.Sector);
            OwnerRequest.RequireIdle(new WindowsUefi.ShimRequests(nv));
            if(action!="remove" && action!="cleanup") {
                NativeImage.CheckStorage(pc);
                Require(pc.HibernateOff && pc.EfiFree>=(24L<<20)+files.Values.Sum(x=>x.LongLength)+
                    files["shimx64.efi"].Length+files["mmx64.efi"].Length,
                    "Check hibernation and free EFI space.");
                CheckImage();
            }
            Console.WriteLine("Windows boot path and target checked.");
            RestartRequest.CheckUpdates();
        }
        if(action=="status") {
            Console.WriteLine("PASS ASUS, Windows first, Secure Boot, space, image header and session records.");
            Console.WriteLine("Owner and driver key enrollment cannot be inferred here.");
            return;
        }
        if(action=="enroll" && !MigrationKit.Exists(state))NativeSetup.PrivateDir(state,false);
        if(action!="cleanup" || MigrationKit.Exists(state))NativeSetup.Owned(state);
        if(OwnerTrial.Handles(action)) {
            OwnerTrial.ApprovalOperation(action,pc,esp,state,Image,cert,Get("manager.efi"),Get("shim.efi"));
            return;
        }
        var requests=new WindowsUefi.ShimRequests(nv);
        var journal=new OwnerJournal(state,Windows,Esp,Image,cert);
        if(action=="cleanup") {
            Console.WriteLine("Windows cannot verify MOK removal. Only after confirming the preview key is absent,");
            Console.WriteLine("type withdrawn to retire this preview's temporary boot files and entries.");
            Require(Console.ReadLine()=="withdrawn","Cleanup canceled.");
            journal.Reconcile(requests,nv);
            Require(!MigrationKit.Exists(state) || !Directory.EnumerateFileSystemEntries(state).Any(),
                "Review the state directory first.");
            MigrationRunner.WithEsp(Esp,efi=>{
                OwnerRequest.RequireIdle(requests);
                Cleanup(nv,esp,cert,efi);
            });
            if(MigrationKit.Exists(state))Directory.Delete(state,false);
            Console.WriteLine("Preview files retired. No trust databases were edited by cleanup.");
            return;
        }
        Require(action=="boot","Unexpected preview operation.");
        Console.WriteLine("Only after checking the enrolled owner. Disconnect other drives and networking.");
        Console.WriteLine("Type preview to add the temporary EFI files and select Mint once. Local changes will be lost.");
        Require(Console.ReadLine()=="preview","Preview canceled.");
        journal.Reconcile(requests,nv);
        Prepare(nv,esp,op=>MigrationRunner.WithEsp(Esp,op),
            efi=>new DriveInfo(Path.GetPathRoot(efi)).AvailableFreeSpace,()=>OwnerRequest.RequireIdle(requests));
        Console.WriteLine("Restart normally. Windows remains first after this one-time preview.");
    }
}
