// Signed menu lifecycle. A Windows-first trial must complete on the signed
// image before this program can promote its shim in the firmware boot order.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
#if SIGNED_PROFILES
using Console=ProfilePrompt;
using ProtectedTrial=BootProfile;
#endif

sealed partial class MintMenu : MintBootFiles {
    internal readonly string Build,Seed;
    readonly string layout,retired,storage,store,dir;
    readonly byte[] cert;
    readonly Dictionary<string,byte[]> modules=new Dictionary<string,byte[]>();
    readonly Dictionary<string,byte[]> initial;
    static byte[] Get(string name) { return ProtectedTrial.Resource(name); }
    static string Text(string name) { return Encoding.ASCII.GetString(Get(name)); }
    static string[] Pair() {
        var lines=Text("pair").Split('\n');
        Require(lines.Length==9 && lines[0]=="Mint-Menu-1" && lines[8]=="" &&
            Regex.IsMatch(lines[6],@"\A(?!0{32})[0-9a-f]{32}\z") && lines[6]!=lines[7],
            "Wrong signed menu profile.");
        return lines;
    }
    internal MintMenu():this(Pair()) {}
    MintMenu(string[] p):base(p[1],p[2],p[3],p[4],p[5],p[7],"Unsplit Secure Boot",
        Get("shim.efi"),Get("menu.efi"),Get("direct.efi"),Get("manager.efi")) {
        Build=p[6]; cert=Get("owner.der"); layout=Text("layout"); retired=Text("retired");
        Seed=Text("closed.dat").TrimEnd('\n');
        dir=@"C:\Unsplit-"+Token;
        storage=@"C:\UnsplitMenu-"+Build;
        store=@"C:\UnsplitDrivers-"+Build;
        initial=new Dictionary<string,byte[]> {
            {"menu.env",Get("menu.env")},{"last.env",Get("last.env")},{"closed.dat",Get("closed.dat")} };
        Require(new[]{Seed,retired,layout}.All(s=>Regex.IsMatch(s,@"\A[0-9a-f]{64}\z")) &&
            Text("closed.dat")==Seed+"\n" && Text("last.env")==Block("us_last=linux\n") &&
            Text("menu.env")==Block("us_mode=remember\nus_default=windows\nus_delay=5\n"),
            "Unexpected startup state.");
        foreach(var name in new[]{"nvidia.ko","nvidia-drm.ko","nvidia-modeset.ko","nvidia-peermem.ko","nvidia-uvm.ko"})
            modules.Add(name,Get(name));
        Require(Text("driver-sums")==String.Concat(modules.OrderBy(p1=>p1.Key,StringComparer.Ordinal).Select(
            item=>MigrationKit.Hash(item.Value)+"  "+item.Key+"\n")),"Driver file verification failed.");
    }
    static string Block(string values) { return ("# GRUB Environment Block\n"+values).PadRight(1024,'#'); }
    internal string State(string efi) { return Path.Combine(efi,"Unsplit-State-"+Build); }
    static void Private(string path) {
        if(!MigrationKit.Exists(path))NativeSetup.PrivateDir(path,false);
        NativeSetup.Owned(path);
    }
    static void Publish(string folder,Dictionary<string,byte[]> wanted) {
        Missing(folder,wanted);
        Directory.CreateDirectory(folder);
        foreach(var pair in wanted) {
            var path=Path.Combine(folder,pair.Key);
            if(!MigrationKit.Exists(path))MigrationKit.Create(path,pair.Value);
        }
        Require(Missing(folder,wanted)==0,"Files changed during staging.");
    }
    static byte[] Read(string path,long limit) {
        Require(MigrationKit.Exists(path) && new FileInfo(path).Length<=limit,
            "Missing or oversized file. Check "+Path.GetFileName(path)+".");
        return File.ReadAllBytes(path);
    }
    internal string Receipt(string folder,bool trial,bool recurring=false) {
        MintSlot.CheckMarkers(folder);
        Require(MigrationKit.Matches(Path.Combine(folder,"complete"),Token+"\n") &&
            new[]{"restart.req","mint-request","switch"}.All(name=>!MigrationKit.Exists(Path.Combine(folder,name))),
            "Finish the previous Windows or Mint switch first.");
        byte[] closed=Read(Path.Combine(folder,"closed"),256);
        string hash=MigrationKit.Hash(closed);
        bool returned=Regex.IsMatch(Encoding.ASCII.GetString(closed),@"\Amint-checked Mint-Menu-1 "+
            Image.ToString("D")+" "+Build+@" (?!0{32} )[0-9a-f]{32} "+
            (recurring?@"(?!0{64}\n)[0-9a-f]{64}":Seed)+@"\n\z");
        if(trial)Require(returned,"No verified return from the new menu. Keep Windows first.");
        else Require(hash==Seed,returned ?
            "Mint has returned from its one-time boot. Run 'verify' to check both shutdown records before activation." :
            "The previously witnessed shutdown changed. Keep the current files.");
        return hash;
    }
    // The private upgrade kit pins one known obsolete Unsplit image. The
    // signed slots, other loaders and the Microsoft directory are excluded.
    internal static void Archive(string efi,string destination,string expected,bool write) {
        string folder=Path.Combine(efi,"Unsplit"), path=Path.Combine(folder,"mint-v19.efi");
        string saved=Path.Combine(destination,"mint-v19.efi");
        Require(MigrationKit.Exists(folder),"Cannot identify the old Unsplit directory.");
        var bytes=Read(path,64L<<20);
        Require(MigrationKit.Hash(bytes)==expected,"The old Unsplit image differs. Preserve it.");
        if(MigrationKit.Exists(saved))
            Require(Read(saved,bytes.Length).SequenceEqual(bytes),"The saved copy differs. Preserve both files.");
        if(!write)return;
        if(!MigrationKit.Exists(saved))MigrationKit.Create(saved,bytes);
        Require(Read(saved,bytes.Length).SequenceEqual(bytes) && Read(path,bytes.Length).SequenceEqual(bytes),
            "Could not verify both copies. No space reclaimed.");
        File.Delete(path);
    }
    static long Free(string efi) { return new DriveInfo(Path.GetPathRoot(efi)).AvailableFreeSpace; }
    static void CheckFat(string efi) {
        var drive=new DriveInfo(Path.GetPathRoot(efi));
        Require(drive.DriveFormat=="FAT32","Unexpected EFI filesystem.");
        var start=new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"chkdsk.exe"),drive.Name.Substring(0,2)) {
            UseShellExecute=false,WorkingDirectory=Environment.SystemDirectory,CreateNoWindow=true,
            RedirectStandardInput=true,RedirectStandardOutput=true
        };
        using(var p=Process.Start(start)) {
            p.StandardInput.Close();
            string report=p.StandardOutput.ReadToEnd();
            p.WaitForExit();
            Require(p.ExitCode==0 && report.Length!=0,"The read-only EFI check did not pass. Keep Windows first.");
        }
    }
    void Prepare(string efi,bool write) {
        CheckFat(efi);
        long required=RemainingSpaceNeeded(efi,cert)+Missing(State(efi),initial)+(1L<<20);
        long available=Free(efi);
        if(available<required) {
            Archive(efi,storage,retired,false);
            long size=new FileInfo(Path.Combine(efi,"Unsplit","mint-v19.efi")).Length;
            Require(available+size>=required,"Insufficient EFI space even with the old image archived.");
            Console.WriteLine("Move the verified old Unsplit mint-v19.efi to "+storage+" to free EFI space.");
            if(write)Archive(efi,storage,retired,true);
        }
        if(!write)return;
        Require(Free(efi)>=required,"Keep 24 MiB free on the EFI partition.");
        Publish(State(efi),initial);
        Stage(efi,Free(efi));
        Verify(efi);
    }
    internal void CheckReady(string efi,string folder,bool trial) {
        Verify(efi);
        string digest=Receipt(folder,trial);
        var expected=new Dictionary<string,byte[]>(initial);
        expected["closed.dat"]=Encoding.ASCII.GetBytes(digest+"\n");
        Require(Missing(State(efi),expected)==0,
            "Startup files or shutdown proof differ. Keep Windows first.");
    }
    // Inspect a later shutdown without treating a later return as the first trial.
    // Preferences can be changed in GRUB. The independent receipt still has to match.
    internal void InspectReturn(string efi,string folder) {
        Verify(efi);
        string digest=Receipt(folder,true,true);
        var state=State(efi);
        var last=Read(Path.Combine(state,"last.env"),1024);
        var prefs=Read(Path.Combine(state,"menu.env"),1024);
        Require(new[]{"linux","windows"}.Any(os=>last.SequenceEqual(
            Encoding.ASCII.GetBytes(Block("us_last="+os+"\n")))),"The signed menu is waiting for a clean shutdown.");
        string values=Encoding.ASCII.GetString(prefs).TrimEnd('#');
        Require(prefs.Length==1024 && Regex.IsMatch(values,
            @"\A# GRUB Environment Block\nus_mode=(remember|fixed)\nus_default=(windows|linux)\nus_delay=(3|5|10|30|-1)\n\z"),
            "Check signed menu preferences.");
        Require(Missing(state,new Dictionary<string,byte[]> {
            {"closed.dat",Encoding.ASCII.GetBytes(digest+"\n")},{"last.env",last},{"menu.env",prefs}
        })==0,"The EFI and Linux shutdown records differ. Keep the records for review.");
    }
    // If the first boot stopped during read-only checks, a fresh Windows
    // check may rearm exactly the witnessed seed. Never issue a receipt.
    internal void Rearm(string efi,string folder) {
        Verify(efi);
        Receipt(folder,false);
        var path=Path.Combine(State(efi),"last.env");
        byte[] last=Read(path,1024);
        Require(new[]{"waiting","windows"}.Any(name=>last.SequenceEqual(
            Encoding.ASCII.GetBytes(Block("us_last="+name+"\n")))),
            "Unexpected boot status. Preserve the startup files.");
        var expected=new Dictionary<string,byte[]>(initial);
        expected["last.env"]=last;
        Require(Missing(State(efi),expected)==0,"The initial menu or shutdown proof changed.");
        using(var f=new FileStream(path,FileMode.Open,FileAccess.ReadWrite,FileShare.None)) {
            byte[] current=new byte[1024];
            Require(f.Length==current.Length && f.Read(current,0,current.Length)==current.Length &&
                current.SequenceEqual(last),"Startup state changed.");
            Receipt(folder,false);
            f.Position=0;
            f.Write(initial["last.env"],0,1024);
            f.Flush(true);
        }
        CheckReady(efi,folder,false);
    }
    internal void Promote(IUefi nv,Inventory.Part esp,string efi,string folder,long sector=512) {
        var entry=Entry(nv,esp,sector);
        entry.RequireWindowsDefault(esp,sector);
        CheckReady(efi,folder,true);
        ushort id=Existing(entry)??entry.Allocate();
        entry.CheckSlot(id,false,true);
        entry.RequireWindowsDefault(esp,sector);
        entry.Keep(id);
        Require(entry.IsFirst(id),"Check the firmware boot order before restarting.");
    }
    internal void WindowsFirst(IUefi nv,Inventory.Part esp,long sector=512) {
        var entry=Entry(nv,esp,sector);
        var active=Enumerable.Range(256,256).Select(i=>(ushort)i).Where(entry.Registered).ToArray();
        Require(active.Length==1,"Cannot identify a single installed signed menu.");
        entry.PreferDirectWindows(active[0],esp,false,sector);
        entry.RequireWindowsDefault(esp,sector);
        entry.Remove(active[0]);
        entry.RequireWindowsDefault(esp,sector);
    }
    void CheckHost(Inventory pc) {
        CheckDisk(pc,layout);
        NativeImage.CheckStorage(pc);
        Require(ProtectedSetup.Accepts(pc,false) && pc.HibernateOff && !MigrationKit.Exists(@"C:\hiberfil.sys"),
            "This build needs Secure Boot, decrypted Windows, and hibernation and Fast Startup off.");
        Require(MintImageAccess.Check(dir,Image,false),"Check Mint file permissions before continuing.");
    }
    void Approval(string action,Inventory pc) {
        OwnerTrial.ApprovalOperation(action,pc,pc.Parts[0],storage,Image,cert,Get("manager.efi"),Get("shim.efi"));
    }
    internal void Run(string action) {
        RequireAsus();
        var pc=Inventory.Scan();
        CheckDisk(pc,layout);
        var esp=pc.Parts[0];
        var nv=new WindowsUefi();
        var entry=Entry(nv,esp,512);
        var requests=new WindowsUefi.ShimRequests(nv);
        if(action=="windows") {
            WindowsFirst(nv,esp);
            Console.WriteLine("Windows Boot Manager restored. Mint, its files and the certificate are preserved.");
            return;
        }
        if(action=="cancel-boot") {
            Cancel(nv,esp,512);
            Console.WriteLine("Checked for and canceled only this menu's one-time selection.");
            return;
        }
        if(action=="cancel-enroll" || action=="cancel-remove" || action=="remove") {
            NativeSetup.Owned(storage);
            if(action=="remove") {
                entry.RequireWindowsDefault(esp,512);
                Existing(entry);
            }
            Approval(action,pc);
            return;
        }
        WindowsUefi.RequireSecureBoot(nv);
        OwnerRequest.RequireIdle(requests);
        if(action=="inspect") {
            CheckHost(pc);
            NativeSetup.Owned(store);
            Require(Missing(store,modules)==0,"Check the paired signed drivers.");
            var slots=Enumerable.Range(256,256).Select(i=>(ushort)i).Where(entry.Registered).ToArray();
            Require(slots.Length==1 && entry.IsFirst(slots[0]) && nv.Read("BootNext")==null,
                "The signed menu is not first or a one-time boot is pending.");
            MigrationRunner.WithEsp(Esp,efi=>{CheckFat(efi);InspectReturn(efi,dir);});
            Console.WriteLine("Unsplit Secure Boot is first. Startup files, NVIDIA modules and both shutdown records match.");
            return;
        }
        entry.RequireWindowsDefault(esp,512);
        CheckHost(pc);
        bool verified=action=="verify" || action=="activate";
        Receipt(dir,verified);
        if(MigrationKit.Exists(storage))NativeSetup.Owned(storage);
        if(MigrationKit.Exists(store)) {
            NativeSetup.Owned(store);
            Missing(store,modules);
        }
        if(action=="check" || action=="install") {
            Existing(entry);
            MigrationRunner.WithEsp(Esp,efi=>Prepare(efi,false));
            Console.WriteLine("Checked the paired ASUS, EFI filesystem, space, Windows boot path and prior Mint receipt.");
            if(action=="check")return;
            RestartRequest.CheckUpdates();
            Console.WriteLine("Stage the menu and drivers and save the old file if needed. Windows stays first.");
            Console.WriteLine("Type install to continue.");
            Require(Console.ReadLine()=="install","Canceled.");
            Private(storage);
            Private(store);
            Publish(store,modules);
            entry.RequireWindowsDefault(esp,512);
            Receipt(dir,false);
            MigrationRunner.WithEsp(Esp,efi=>Prepare(efi,true));
            CheckHost(Inventory.Scan());
            MigrationRunner.WithEsp(Esp,efi=>{
                CheckFat(efi);
                CheckReady(efi,dir,false);
            });
            Approval("enroll",pc);
            return;
        }
        NativeSetup.Owned(storage);
        NativeSetup.Owned(store);
        Require(Missing(store,modules)==0,"Check the paired signed drivers.");
        if(action!="verify") {
            RestartRequest.CheckUpdates();
            new OwnerJournal(storage,Windows,Esp,Image,cert).Reconcile(requests,nv);
        }
        MigrationRunner.WithEsp(Esp,efi=>{
            CheckFat(efi);
            if(action=="retry") {
                Existing(entry);
                Rearm(efi,dir);
            }
            CheckReady(efi,dir,verified);
            if(action=="activate")Promote(nv,esp,efi,dir);
        });
        if(verified) {
            Console.WriteLine(action=="verify" ? "Both shutdown records match. If Mint worked, run 'activate' to show Unsplit Secure Boot at every startup." :
                "Unsplit Secure Boot is first. Windows Boot Manager remains available.");
            return;
        }
        Require(action=="try" || action=="retry","Unknown operation.");
        QueueVerified(nv,esp,512);
        Console.WriteLine("Restart normally. The signed menu will appear once. Windows remains the default.");
        Console.WriteLine("After Mint starts, restart normally into Windows. Run 'verify', then 'activate' to keep the menu.");
    }
#if !SIGNED_PROFILES
    [STAThread]
    public static int Main(string[] args) {
        try {
            Require(args.Length==1 && new[]{"check-kit","check","install","try","retry","cancel-boot","verify","inspect",
                "activate","windows","remove","cancel-enroll","cancel-remove"}.Contains(args[0]),
                "Choose check, install, try, verify, activate or windows.");
            var menu=new MintMenu();
            Console.WriteLine("Menu owner SHA-256 "+MigrationKit.Hash(menu.cert));
            if(args[0]=="check-kit")return 0;
            if(args[0]!="check" && args[0]!="verify")OwnerTrial.RequireConsole();
            using(var gate=new Mutex(false,@"Global\UnsplitMigration")) {
                try { Require(gate.WaitOne(0),"Another operation is active."); }
                catch(AbandonedMutexException) {}
                try { menu.Run(args[0]); } finally { gate.ReleaseMutex(); }
            }
            return 0;
        } catch(Exception e) { Console.Error.WriteLine(e.Message);return 1; }
    }
#endif
}
