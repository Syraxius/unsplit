// Qualification only. The kit builder embeds one approved conversion and
// signed boot chain for one disposable, pre-provisioned Windows guest.
using System;
using System.IO;
using System.Management;
using System.Reflection;
using System.Text;

internal static class ProtectedTrial {
    internal static byte[] Resource(string name) {
        using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
        using(var data=new MemoryStream()) {
            stream.CopyTo(data);
            return data.ToArray();
        }
    }

    internal static bool Fixture(int index) {
        using(var query=new ManagementObjectSearcher("SELECT Model FROM Win32_DiskDrive WHERE Index="+index))
        using(var disks=query.Get()) {
            if(disks.Count!=1)return false;
            foreach(ManagementObject disk in disks)
                return Convert.ToString(disk["Model"]).Trim()=="UNSPLIT-AUTH-LAB";
        }
        return false;
    }

    [STAThread]
    static int Main(string[] args) {
        try {
            using(var mutex=new System.Threading.Mutex(false,@"Global\UnsplitMigration")) {
                try {
                    if(!mutex.WaitOne(0))throw new IOException("Another Unsplit operation is running.");
                } catch(System.Threading.AbandonedMutexException) { /* Reconcile the recorded state below. */ }
                try { return Run(args); } finally { mutex.ReleaseMutex(); }
            }
        } catch(Exception error) {
            Console.Error.WriteLine(error.Message);
            return 1;
        }
    }
    static int Run(string[] args) {
#if OWNER_KEY
            const bool encrypted=false;
#else
            const bool encrypted=true;
#endif
            if(args.Length!=1 && !(args.Length==2 && args[0]=="queue"))
                throw new ArgumentException("Choose one test operation.");
            var pc=Inventory.Scan();
            NativeImage.CheckStorage(pc);
            var host=new Guid(Encoding.ASCII.GetString(Resource("partition")));
            NativeImage.Check(pc.Parts[pc.OS].Id==host && Fixture(pc.DiskNumber) &&
                File.ReadAllText(@"C:\Unsplit\seed.txt").Trim()=="US-WIN-AUTH-LAB" &&
                ProtectedSetup.Accepts(pc,encrypted),"Requires the paired Secure Boot test fixture.");
            var image=new NativeImage(Resource("manifest"));
            string folder=image.Folder, disk=Path.Combine(folder,"system.raw");
#if OWNER_KEY
            if(OwnerTrial.Operation(args[0],pc,image))return 0;
#endif
            if(args[0]=="stage") {
                string source=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"system.raw");
                NativeImage.Check(!MigrationKit.Exists(folder) && pc.Free>=image.Size+42*NativeImage.GiB &&
                    NativeImage.SizeOf(source,image.Size)==image.Size,"Check lab storage and source.");
                NativeSetup.PrivateDir(folder,false);
                NativeImage.Copy(source,disk,image.Hash,image.Size,true);
                image.CheckRoot(disk);
                MigrationKit.Create(Path.Combine(folder,"manifest"),image.Manifest);
                MigrationKit.Create(Path.Combine(folder,"complete"),Encoding.ASCII.GetBytes(image.Token+"\n"));
            } else if(args[0]=="queue" || args[0]=="cancel") {
                var shim=Resource("shim.efi");
                var uki=Resource("direct.efi");
                bool measured=Assembly.GetExecutingAssembly().GetManifestResourceInfo("esp")!=null;
                byte[] menu=measured?Resource("menu.efi"):null;
                var setup=new ProtectedSetup(host,MigrationKit.Hash(image.Manifest),
                    MigrationKit.Hash(shim),MigrationKit.Hash(uki),encrypted,
                    measured?new Guid(Encoding.ASCII.GetString(Resource("esp"))):Guid.Empty,
                    measured?MigrationKit.Hash(menu):null);
                if(args[0]=="cancel")setup.Cancel(image);
                else {
                    string serial=null;
                    if(args.Length==2) {
                        string path=Path.GetFullPath(args[1]);
                        NativeImage.Check(path.StartsWith(@"C:\",StringComparison.OrdinalIgnoreCase) &&
                            MigrationKit.Exists(path) && new FileInfo(path).Length<=4194304,
                            "Supply a local serial capture of at most 4 MiB.");
                        serial=File.ReadAllText(path);
                    }
                    setup.Queue(image,shim,uki,menu,serial);
                }
            } else if(args[0]=="check-ext4" || args[0]=="check") {
                NativeSetup.Owned(folder);
                NativeSetup.CheckMarkers(image,folder);
                NativeImage.Check(MigrationKit.Hash(NativeImage.Read(folder).Manifest)==MigrationKit.Hash(image.Manifest) &&
                    RestartRequest.Ext4Checked(folder,host,new Guid(image.Id)),
                    "No ext4 check for the current switch.");
                image.CheckRoot(disk,NativeImage.Ceiling(pc.Parts[pc.OS].Size));
                Console.WriteLine("Switch SHA-256 "+MigrationKit.Hash(File.ReadAllBytes(Path.Combine(folder,"switch"))));
                Console.WriteLine("ext4 checked. Final Windows volume closure is unverified from this OS.");
                if(args[0]=="check")return 2;
            } else throw new ArgumentException("Unknown qualification operation.");
            Console.WriteLine("PASS protected trial "+args[0]);
            return 0;
    }
}
