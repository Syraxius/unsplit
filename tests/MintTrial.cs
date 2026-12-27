// Windows qualification entry for a trusted pair. It can only inspect real
// hardware. All mutating verbs require the disposable Windows fixture.
using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;

static class MintTrial {
    static byte[] Get(string name) { return ProtectedTrial.Resource(name); }
    static MintSlot Load(string name) {
        return new MintSlot(Encoding.ASCII.GetString(Get(name+".pair")),Get("shim.efi"),
            Get(name+".menu"),Get(name+".linux"),Get("manager.efi"));
    }
    static void Need(bool ok,string reason) { MintSlot.Require(ok,reason); }
    internal static void CheckMachine(Inventory pc,MintSlot slot) {
        NativeImage.CheckStorage(pc);
        Need(pc.HibernateOff && ProtectedSetup.Accepts(pc,false) && pc.Sector==512 &&
            pc.Parts.Count==6 && pc.OS==2 && pc.Parts[0].SystemPartition && pc.Parts[0].Number==1 &&
            pc.Parts[0].Id==slot.Esp && pc.Parts[2].Id==slot.Windows && pc.Parts[2].Number==3,
            "Requires the paired disk, Secure Boot on, decrypted Windows and hibernation off.");
    }
    static void CheckImage(MintSlot slot) {
        string dir=@"C:\Unsplit-"+slot.Token;
        MintSlot.CheckMarkers(dir);
        Need(MigrationKit.Matches(Path.Combine(dir,"complete"),slot.Token+"\n") &&
            MigrationKit.Exists(Path.Combine(dir,"closed")),"Review the previous Mint session first.");
        using(var stream=MintMedia.OpenImage(Path.Combine(dir,"mint.ext4"))) {
            Need(LinuxUsage.Image(stream).Capacity==stream.Length,"The Mint filesystem changed size.");
            var id=new byte[16];
            stream.Position=1024+104;
            Need(stream.Read(id,0,16)==16 && BitConverter.ToString(id).Replace("-","").ToLowerInvariant()==
                slot.Image.ToString("N"),"Different Mint image.");
        }
    }
    [STAThread]
    public static int Main(string[] args) {
        try {
            if(args.Length==1 && args[0]=="check-kit") {
                Load("current").Pair(Load("previous"));
                Console.WriteLine("PASS embedded Mint pair");
                return 0;
            }
            Need((args.Length==1 || (args.Length==2 && (args[0].StartsWith("try-",StringComparison.Ordinal) ||
                args[0].StartsWith("retire-",StringComparison.Ordinal)))) &&
                new[]{"status","stage","enroll","cancel-enroll","remove","cancel-remove",
                "try-current","try-previous","cancel-current","cancel-previous","retire-current","retire-previous"}
                .Contains(args[0]),"Choose one paired Mint operation.");
            using(var gate=new Mutex(false,@"Global\UnsplitMigration")) {
                try { Need(gate.WaitOne(0),"Another operation is active."); }
                catch(AbandonedMutexException) { /* Recheck durable state below. */ }
                try { Run(args[0],args.Length==2?args[1]:null); } finally { gate.ReleaseMutex(); }
            }
            return 0;
        } catch(Exception e) { Console.Error.WriteLine(e.Message);return 1; }
    }
    static void Run(string action,string capture) {
        var current=Load("current");
        var previous=Load("previous");
        current.Pair(previous);
        Console.WriteLine("Current "+current.Release+"    Previous "+previous.Release);
        Console.WriteLine("Owner SHA-256 "+MigrationKit.Hash(Get("owner.der")));
        var pc=Inventory.Scan();
        Need(pc.OS>=0 && pc.Parts[pc.OS].Id==current.Windows && pc.Parts[0].Id==current.Esp,
            "This kit is for a different disk.");
        var esp=pc.Parts[0];
        if(action=="status") {
            Console.WriteLine("Secure Boot "+pc.SecureBoot+"    Windows "+pc.Encryption);
            CheckMachine(pc,current);
            WindowsUefi.RequireSecureBoot(new WindowsUefi());
            CheckImage(current);
            Console.WriteLine("Image header and Windows prerequisites checked. Trust and shutdown unconfirmed.");
            return;
        }
        Need(ProtectedTrial.Fixture(pc.DiskNumber) &&
            new[]{"","\n","\r\n"}.Any(end=>MigrationKit.Matches(@"C:\Unsplit\seed.txt","US-WIN-AUTH-LAB"+end)),
            "Only the disposable Windows fixture supports changes.");
        string serial=null;
        if(capture!=null) {
            var path=Path.GetFullPath(capture);
            Need(path.StartsWith(@"C:\",StringComparison.OrdinalIgnoreCase) && MigrationKit.Exists(path) &&
                new FileInfo(path).Length<=4194304,"Use an independent local serial capture up to 4 MiB.");
            serial=File.ReadAllText(path);
        }
        var nv=new WindowsUefi();
        bool usePrevious=action.EndsWith("-previous",StringComparison.Ordinal);
        var slot=usePrevious?previous:current;
        var other=usePrevious?current:previous;
        string state=@"C:\UnsplitMint-"+current.Image.ToString("N");
        string folder=@"C:\Unsplit-"+current.Token;
        bool cancel=action.StartsWith("cancel-",StringComparison.Ordinal);
        if(cancel && !OwnerTrial.Handles(action)) {
            NativeSetup.Owned(folder);
            slot.Revoke(folder,()=>slot.Cancel(nv,esp,pc.Sector));
            return;
        }
        if(!cancel) {
            CheckMachine(pc,current);
            WindowsUefi.RequireSecureBoot(nv);
            slot.Entry(nv,esp,pc.Sector).RequireWindowsDefault(esp,pc.Sector);
            RestartRequest.CheckUpdates();
            if(action!="remove") {
                NativeSetup.Owned(folder);
                CheckImage(current);
            }
        }
        if(action=="stage" && !MigrationKit.Exists(state))NativeSetup.PrivateDir(state,false);
        NativeSetup.Owned(state);
        if(OwnerTrial.Handles(action)) {
            OwnerTrial.ApprovalOperation(action,pc,esp,state,current.Image,Get("owner.der"),Get("manager.efi"),Get("shim.efi"));
            return;
        }
        var requests=new WindowsUefi.ShimRequests(nv);
        var journal=new OwnerJournal(state,current.Windows,current.Esp,current.Image,Get("owner.der"));
        if(journal.Reconcile(requests,nv))
            Console.WriteLine("Approval request consumed. Shim will verify trust at startup.");
        MigrationRunner.WithEsp(esp.Id,efi=>{
            OwnerRequest.RequireIdle(requests);
            if(action=="stage") {
                var volume=new DriveInfo(Path.GetPathRoot(efi));
                previous.Stage(efi,volume.AvailableFreeSpace);
                current.Stage(efi,volume.AvailableFreeSpace);
                Console.WriteLine("Both boot versions verified. No restart requested.");
            } else if(action.StartsWith("try-",StringComparison.Ordinal)) {
                slot.Verify(efi);
                slot.Arm(folder,serial,other,()=>slot.Queue(nv,esp,pc.Sector,efi));
                Console.WriteLine("One boot of "+slot.Release+" queued. Windows remains first.");
            } else {
                Need(action.StartsWith("retire-",StringComparison.Ordinal) && !Console.IsInputRedirected,
                    "Select a specific version to retire.");
                Console.WriteLine("Type "+slot.Release+" to remove only its EFI files and temporary entry.");
                Need(Console.ReadLine()==slot.Release,"Nothing retired.");
                slot.Retire(nv,esp,pc.Sector,efi,other,folder,serial);
                Console.WriteLine("The other boot version and Mint image were kept.");
            }
        });
    }
}
