// Compiled only for the offline Enterprise audit guest, never for an installer.
using System;
using System.IO;
using System.Linq;
using System.Management;
using System.Reflection;
using System.Text;

static class SystemTrial {
    static byte[] Get(string name) {
        using(var input=Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
        using(var result=new MemoryStream()) {input.CopyTo(result);return result.ToArray();}
    }
    static string Text(string name) {return Encoding.ASCII.GetString(Get(name));}
    static void Need(bool ok,string name) {if(!ok)throw new InvalidDataException(name);}
    static int Main(string[] args) {
        try {
            var phase=Text("phase");
            Need(args.Length==1 && args[0]==phase && Environment.Is64BitProcess,"phase");
            using(var query=new ManagementObjectSearcher("SELECT Model,SerialNumber FROM Win32_DiskDrive WHERE Index=0"))
            using(var disks=query.Get()) {
                var drive=disks.Cast<ManagementObject>().Single();
                Need(((string)drive["Model"]).StartsWith("UNSPLIT-AUTH-LAB",StringComparison.Ordinal) &&
                    ((string)drive["SerialNumber"]).Trim()=="OPT-D-TEST","virtual disk");
            }
            var pc=Inventory.Scan();
            var nv=new WindowsUefi();
            WindowsUefi.RequireSecureBoot(nv);
            Need(pc.WindowsSku==129 && pc.Admin && pc.SupportedDisk && pc.DiskSize==(68L<<30) &&
                pc.DiskNumber==0 && pc.OS==2 && pc.Sector==512 && pc.Parts.Count==3 &&
                pc.DiskId==Guid.Parse(Text("disk")) && !pc.HasExternalKey && pc.HibernateOff &&
                File.ReadAllText(@"C:\Unsplit\seed.txt").Trim()=="US-WIN-AUTH-LAB","inventory");
            var esp=pc.Parts[0];
            var slot=new MintSlot(Text("pair"),Get("shim"),Get("menu"),Get("linux"),Get("manager"));
            Need(slot.RecoveryId!=Guid.Empty && slot.Windows==pc.Parts[2].Id && slot.Esp==esp.Id,"pairing");
            var entry=slot.Entry(nv,esp,512);
            entry.RequireWindowsDefault(esp,512);
            string state=@"C:\Unsplit\"+slot.Build;
            bool stage=phase=="stage" || phase=="upgrade";
            bool pin=phase=="add" || phase=="confirm";
            Need(slot.AcceptsHost(pc)==(stage || pin) && pc.HasTpmProtector && pc.UsesXts && pc.HasRecoveryPassword &&
                pc.Encryption=="BitLocker protected" && pc.SecureBoot=="On","protector check");
            MigrationRunner.WithEsp(slot.Esp,efi=>{
                string folder=Path.Combine(efi,slot.Folder);
                if(stage) {
                    slot.CheckSeal(efi,state,false,false);
                    slot.Stage(efi,pc.EfiFree);
                    slot.Verify(efi);
                    slot.Queue(nv,esp,512,efi);
                    Console.WriteLine("PASS Windows installer staged and queued a single boot");
                } else if(pin) {
                    Need(File.ReadAllText(@"C:\desktop-ok").Trim()==slot.Build,"desktop witness");
                    Directory.CreateDirectory(state);
                    slot.CheckSeal(efi,state,true,true);
                    slot.CheckSeal(efi,state,false,false);
                    Console.WriteLine("PASS verified seal pinned");
                } else if(phase=="retire" || phase=="remove") {
                    slot.CheckSeal(efi,state,false,false);
                    slot.Verify(efi);
                    Console.WriteLine("PASS retired protector refused by installer");
                } else if(phase=="clean") {
                    slot.CheckSeal(efi,state,false,false);
                    slot.Verify(efi);
                    slot.Cleanup(nv,esp,Get("cert"),efi);
                    Need(!Directory.Exists(folder) && !slot.Existing(entry).HasValue,"cleanup");
                    Console.WriteLine("PASS installer removed matched EFI slot");
                } else throw new InvalidDataException("unknown stage");
            });
            return 0;
        } catch(Exception e) {
            Console.WriteLine("STOP adapter "+e.GetType().Name+" "+e.Message);
            return 1;
        }
    }
}
