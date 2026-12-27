using Microsoft.Win32;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

sealed partial class MigrationKit {
    public static void Require(bool condition,string message) {
        if (!condition) throw new InvalidDataException(message);
    }
    public static string Hash(byte[] data) {
        using (var sha=SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(data)).Replace("-","").ToLowerInvariant();
    }
    public static bool Exists(string path) {
        try {
            var attrs=File.GetAttributes(path);
            Require((attrs & FileAttributes.ReparsePoint)==0,"Unexpected redirection. No changes allowed.");
            return true;
        } catch (FileNotFoundException) { return false; }
        catch (DirectoryNotFoundException) { return false; }
    }
    public static bool Matches(string path,string expected) {
        return Exists(path) && new FileInfo(path).Length==expected.Length &&
            File.ReadAllBytes(path).SequenceEqual(Encoding.ASCII.GetBytes(expected));
    }
    public static void Create(string path,byte[] data) {
        using (var stream=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
            stream.Write(data,0,data.Length); stream.Flush(true);
        }
        Require(File.ReadAllBytes(path).SequenceEqual(data),"Write verification failed.");
    }
}

static partial class MigrationRunner {
    static void Run(string exe,string args) {
        var cmd=new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,exe),args) {
            UseShellExecute=false, WorkingDirectory=Environment.SystemDirectory, CreateNoWindow=true
        };
        using (var p=Process.Start(cmd)) {
            p.WaitForExit();
            if (p.ExitCode!=0) throw new IOException(exe+" failed ("+p.ExitCode+"). Check Windows and try again.");
        }
    }
    internal static void WithEsp(Guid id,Action<string> operation) {
        string drive=null;
        var used=DriveInfo.GetDrives().Select(d=>d.Name.Substring(0,1)).ToList();
        for (char c='Z';c>='D';c--) if (!used.Contains(c.ToString())) { drive=c.ToString(); break; }
        if (drive==null) throw new IOException("No unused drive letter for EFI verification.");
        Run("mountvol.exe",drive+": /S");
        try {
            MigrationKit.Require(Inventory.MatchesSystemPartition(drive,id),"Windows mounted an unexpected system partition.");
            string efi=drive+@":\EFI\";
            MigrationKit.Require(File.Exists(efi+@"Microsoft\Boot\bootmgfw.efi"),"Missing Windows boot manager.");
            operation(efi);
        } finally { Run("mountvol.exe",drive+": /D"); }
    }
}

#if !NATIVE_ISO
enum MigrationAction { Stage, Retry, Accept, Rollback, Quarantine, CheckRecovery, Reclaim }
enum CopyState { Absent, Partial, Unclosed, Verified, Returned }

// The application contains one immutable pair. Never take loader paths, disk numbers,
// commands or firmware IDs from the command line or the user profile.
sealed partial class MigrationKit {
    public static readonly string[] Names={"mint-v19.efi","unsplitx64.efi","settings.env","migratex64.efi"};
    public const long Margin=42*LinuxUsage.GiB;
    public static long Ceiling(long volume) { return (volume-Margin)/LinuxUsage.GiB*LinuxUsage.GiB; }
    public static bool ValidSize(long bytes,long volume) {
        return bytes>=128*LinuxUsage.GiB && bytes%LinuxUsage.GiB==0 && bytes<=Ceiling(volume) && bytes<=1024*LinuxUsage.GiB;
    }
    public static string[] Previous(bool shared) {
        string file=shared ? "refresh.txt" : "legacy.txt";
        if (Assembly.GetExecutingAssembly().GetManifestResourceInfo(file)==null) return null;
        var hashes=Encoding.ASCII.GetString(Resource(file)).TrimEnd('\n').Split('\n');
        Require(hashes.Length==(shared ? 3 : 2) && hashes.Take(2).All(s=>Regex.IsMatch(s,"^[a-f0-9]{64}$")) &&
            (!shared || hashes[2]=="mint-cap.efi" || hashes[2]=="mint-v18.efi"),"Invalid capacity upgrade.");
        return hashes;
    }
    public static bool Available { get { return Assembly.GetExecutingAssembly().GetManifestResourceInfo("pair.txt")!=null; } }
    public readonly string Token, Identity, Layout;
    public readonly byte[][] Payload;
    public readonly string[] Hashes;
    public string Folder { get { return @"C:\Unsplit-"+Token; } }
    public string Journal { get { return @"SOFTWARE\Unsplit\Migration\"+Token; } }
    static byte[] Resource(string name) {
        using (var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
        using (var buffer=new MemoryStream()) {
            Require(stream!=null && stream.Length<=128*1024*1024,"Missing or invalid migration resource.");
            stream.CopyTo(buffer);
            return buffer.ToArray();
        }
    }
    public static MigrationKit Load() { return new MigrationKit(Encoding.ASCII.GetString(Resource("pair.txt")), Names.Select(Resource).ToArray()); }
    public static string SeedMenu { get { return Encoding.ASCII.GetString(Resource("menu-seed.sha256")); } }
    internal MigrationKit(string manifest,byte[][] payload) {
        var fields=manifest.TrimEnd(new[]{'\n'}).Split(new[]{'\n'});
        Require(fields.Length==8 && fields[0]=="paired-v2" &&
            Guid.ParseExact(fields[3],"D").ToString("D")==fields[3] &&
            Regex.IsMatch(fields[1],"^[a-f0-9]{64}$") && Regex.IsMatch(fields[2],"^[a-f0-9]{64}$"),"Invalid machine pairing.");
        Token=fields[2]; Identity=fields[3]; Layout=fields[1];
        Hashes=fields.Skip(4).ToArray();
        Require(payload.Select(Hash).SequenceEqual(Hashes),"Embedded boot files failed verification.");
        Payload=payload;
    }
    public static string Fingerprint(Inventory pc) {
        var fields=new List<string>{pc.DiskId.ToString("D")};
        foreach (var p in pc.Parts) fields.AddRange(new[]{p.Id.ToString("D"), p.Type,
            p.Start.ToString(CultureInfo.InvariantCulture),p.Size.ToString(CultureInfo.InvariantCulture)});
        return Hash(Encoding.ASCII.GetBytes(String.Join(":",fields)));
    }
    public void Check(Inventory pc,bool rollback) {
        Require(!pc.Example && pc.Admin && pc.Windows11 && pc.Volume=="C:" && pc.FileSystem=="NTFS",
            "Use an administrator account on the paired Windows 11 installation.");
        Require(pc.SupportedDisk && pc.Healthy && pc.Sector==512 && pc.Parts.Count==7 && pc.OS==2 &&
            pc.Parts[0].SystemPartition && pc.Parts[0].Type==Inventory.Esp && pc.Parts[4].Type==Inventory.Linux &&
            pc.Parts.Select((p,i)=>p.Number==i+1 && p.Id!=Guid.Empty).All(x=>x) &&
            pc.DiskId!=Guid.Empty && Fingerprint(pc)==Layout,"Disk identity, partition layout or Windows health changed. No migration.");
        if (rollback) return;
        Require(pc.Encryption=="Decrypted" && pc.SecureBoot=="Off","Requires confirmed decrypted Windows and Secure Boot already off.");
        Require(pc.Parts[4].Usage!=null && pc.Parts[4].Usage.Used < 128*LinuxUsage.GiB*9/10,
                "Original Mint needs clean ext4 and under 115.2 GiB in use.");
    }
    public CopyState Inspect(string dir) {
        return Inspect(dir,0);
    }
    internal CopyState Inspect(string dir,long expectedSize) {
        var state=Receipts(dir);
        if (state!=CopyState.Verified && state!=CopyState.Returned) return state;
        string image=Path.Combine(dir,"mint.ext4");
        Require(Exists(image),"Mint image is missing.");
        using (var stream=new FileStream(image,FileMode.Open,FileAccess.Read,FileShare.None))
            CheckImage(stream,expectedSize);
        return state;
    }
    internal CopyState Receipts(string dir) {
        if (!Exists(dir)) return CopyState.Absent;
        Require(Directory.Exists(dir),"The destination is occupied.");
        if (Exists(Path.Combine(dir,"active09"))) return CopyState.Unclosed;
        if (!Exists(Path.Combine(dir,"complete"))) return CopyState.Partial;
        Require(Matches(Path.Combine(dir,"complete"),Token+"\n"),"Wrong completion record.");
        var record=Path.Combine(dir,"trees.json");
        Require(Exists(record) && new FileInfo(record).Length>0 && new FileInfo(record).Length<=65536,"Missing offline evidence.");
        string closed=Path.Combine(dir,"closed");
        if (!Exists(closed)) return CopyState.Verified;
        Require(Matches(closed,Identity+"\n"),"Invalid shutdown record.");
        return CopyState.Returned;
    }
    internal void CheckImage(FileStream stream,long expectedSize) {
        Require(expectedSize==0 ? ValidSize(stream.Length,new DriveInfo("C").TotalSize) :
            stream.Length==expectedSize,"Unexpected copy size.");
        Require(LinuxUsage.Image(stream).Capacity==stream.Length,"Mint filesystem and image lengths differ.");
        stream.Position=1024+104;
        var uuid=new byte[16];
        Require(stream.Read(uuid,0,16)==16 && BitConverter.ToString(uuid).Replace("-","").ToLowerInvariant()==Identity.Replace("-",""),
                "Mint image identity changed.");
    }
    public void CancelArm(string path) {
        if (!Exists(path)) return;
        Require(new FileInfo(path).Length==75 &&
            Regex.IsMatch(Encoding.ASCII.GetString(File.ReadAllBytes(path)),"^"+Token+" [1-9][0-9]{9}$"),
            "An unexpected approval file exists. Nothing removed.");
        File.Delete(path);
    }
    public void Arm(string path,long time) {
        Require(time>=1000000000 && time<=9999999999,"Invalid system clock.");
        Create(path,Encoding.ASCII.GetBytes(Token+" "+time.ToString(CultureInfo.InvariantCulture)));
    }
    public void Files(string dir,bool first,MigrationAction action,bool copy=false) {
        bool exists=Exists(dir);
        if (first) Require(!exists,"An EFI/Unsplit directory already exists. It will not be replaced.");
        if (!exists && action==MigrationAction.Rollback) return;
        if (!exists && action==MigrationAction.Accept) throw new IOException("Boot files are missing.");
        if (!exists) Directory.CreateDirectory(dir);
        // Write the loader last. A change to settings.env through GRUB is expected.
        int[] required=action==MigrationAction.Rollback ? new[]{0,1,2,3} :
                      copy ? new[]{0,3} : new[]{0,2,1};
        foreach (int i in required) {
            var path=Path.Combine(dir,Names[i]);
            if (Exists(path)) {
                long length=new FileInfo(path).Length;
                Require(length==Payload[i].Length,"Unexpected EFI file size. Inspect manually.");
                if (i!=2) Require(Hash(File.ReadAllBytes(path))==Hashes[i],"Modified EFI executable. Inspect manually.");
            } else if (action==MigrationAction.Accept) throw new IOException("Boot files are incomplete.");
            else if (action!=MigrationAction.Rollback) Create(path,Payload[i]);
        }
        if (action==MigrationAction.Rollback) {
            foreach (int i in new[]{3,1,0,2}) {
                string file=Path.Combine(dir,Names[i]);
                if (Exists(file) && Hash(File.ReadAllBytes(file))==Hashes[i]) File.Delete(file);
            }
            if (!Directory.EnumerateFileSystemEntries(dir).Any()) Directory.Delete(dir);
        }
    }
    public void RetireLauncher(string dir) {
        string path=Path.Combine(dir,Names[3]);
        if (Exists(path) && new FileInfo(path).Length==Payload[3].Length &&
            Hash(File.ReadAllBytes(path))==Hashes[3]) File.Delete(path);
    }
    static byte[] ReadChecked(string path,int length) {
        Require(Exists(path) && new FileInfo(path).Length==length,"Boot file missing or wrong size.");
        return File.ReadAllBytes(path);
    }
    // A completed migration has no original Linux partition. Update only the
    // recognized paired menu. Never stage, recreate or delete other assets here.
    internal bool RefreshMenu(string dir,string previous,bool commit,Action<string,string> swap) {
        Require(Exists(dir) && !Exists(Path.Combine(dir,Names[3])),"Unexpected EFI staging state.");
        string kernel=Path.Combine(dir,Names[0]), active=Path.Combine(dir,Names[1]), prefs=Path.Combine(dir,Names[2]);
        Require(Hash(ReadChecked(kernel,Payload[0].Length))==Hashes[0],"Paired Mint kernel changed.");
        var settings=ReadChecked(prefs,Payload[2].Length);
        var old=ReadChecked(active,Payload[1].Length);
        string prior=Hash(old);
        if (prior==Hashes[1]) return false;
        Require(prior==previous,"Unknown installed menu. No replacement.");
        string saved=Path.Combine(dir,"menu-"+prior+".bak"), staged=Path.Combine(dir,"menu-"+Hashes[1]+".tmp");
        if (Exists(saved)) Require(Hash(ReadChecked(saved,old.Length))==prior,"Menu backup differs.");
        if (Exists(staged)) Require(Hash(ReadChecked(staged,Payload[1].Length))==Hashes[1],"Staged menu differs.");
        if (!commit) return true;
        if (!Exists(saved)) Create(saved,old);
        if (!Exists(staged)) Create(staged,Payload[1]);
        Require(Hash(ReadChecked(saved,old.Length))==prior &&
            Hash(ReadChecked(staged,Payload[1].Length))==Hashes[1] &&
            Hash(ReadChecked(active,old.Length))==prior,"Boot files changed during update.");
        swap(staged,active);
        Require(Hash(ReadChecked(active,Payload[1].Length))==Hashes[1] &&
            settings.SequenceEqual(ReadChecked(prefs,settings.Length)),"Boot menu verification failed. Inspect the ESP before restarting.");
        return true;
    }
}

static partial class MigrationRunner {
    internal static void Esp(Guid id,Action<string> operation,bool requireOriginal=true) {
        WithEsp(id,efi=>{
            if (requireOriginal) MigrationKit.Require(File.Exists(efi+@"ubuntu\shimx64.efi"),"Missing original Mint loader.");
            operation(efi+"Unsplit");
        });
    }
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern bool MoveFileEx(string source,string destination,uint flags);
    public static string UpdateMenu(MigrationKit kit,bool commit) {
        using (var mutex=new Mutex(false,@"Global\UnsplitMigration")) {
            if (!mutex.WaitOne(0)) throw new IOException("Another migration is running.");
            try {
                Ac();
                var pc=Inventory.Scan();
                CheckManagedPc(kit,pc);
                MigrationKit.Require(Management(kit).Normal && kit.Inspect(kit.Folder)==CopyState.Returned &&
                    !MigrationKit.Exists(kit.Folder+".arm"),"A completed, clean migration is required.");
                var esp=pc.Parts[0];
                var entry=new BootEntry(new WindowsUefi(),BootEntry.Encode(esp.Id,esp.Start,esp.Size));
                int slot=Slot(kit);
                MigrationKit.Require(slot>=0 && entry.IsFirst((ushort)slot),"Verify the active Unsplit entry and clear pending boots.");
                bool changed=false;
                using (var key=Registry.LocalMachine.OpenSubKey(kit.Journal,commit)) {
                    MigrationKit.Require(key!=null && (string)key.GetValue("PairedLoader","")==kit.Hashes[0],"Unrecognized paired kernel.");
                    var prior=(string)key.GetValue("MenuHash",MigrationKit.SeedMenu);
                    Esp(esp.Id,dir=>{
                        changed=kit.RefreshMenu(dir,prior,commit,(src,dest)=>{
                            Ac();
                            // Same-directory replacement with write-through. Keep
                            // the checked backup separate from the live filename.
                            if (!MoveFileEx(src,dest,0x1 | 0x8)) throw new System.ComponentModel.Win32Exception();
                        });
                    },false);
                    if (commit) { key.SetValue("MenuHash",kit.Hashes[1]); key.Flush(); }
                }
                return !changed ? "Boot menu already current." : commit ?
                    "Boot menu updated and verified. Saved preferences retained." :
                    "Paired menu verified. Ready to update with a backup.";
            } finally { mutex.ReleaseMutex(); }
        }
    }
    public static void Restart() { Run("shutdown.exe","/r /t 0"); }
    public static int Slot(MigrationKit kit) {
        using (var key=Registry.LocalMachine.OpenSubKey(kit.Journal)) {
            if (key==null) return -1;
            MigrationKit.Require((string)key.GetValue("PairedLoader","")==kit.Hashes[0],
                "Another Unsplit loader is staged. Use its paired installer to roll back the boot files first. Keep the Mint image and leave Windows hibernation off.");
            int id=(int)key.GetValue("Slot",-1);
            MigrationKit.Require(id>=0x100 && id<0x200,"Invalid staging record.");
            return id;
        }
    }
    public static string Progress(MigrationKit kit) {
        using (var key=Registry.LocalMachine.OpenSubKey(kit.Journal))
            return key==null ? "" : (string)key.GetValue("ReclaimStep","");
    }
    public static bool Accepted(MigrationKit kit) {
        using (var key=Registry.LocalMachine.OpenSubKey(kit.Journal))
            return key!=null && (int)key.GetValue("Accepted",0)==1;
    }
    public static string PreviewRecovery(MigrationKit kit) {
        kit.Check(Inventory.Scan(),false);
        return Recovery(kit,false);
    }
    static string Recovery(MigrationKit kit,bool execute) {
        string shell=Path.Combine(Environment.SystemDirectory,@"WindowsPowerShell\v1.0\powershell.exe");
        var cmd=new ProcessStartInfo(shell,"-NoLogo -NoProfile -NonInteractive -Command -") {
            UseShellExecute=false,WorkingDirectory=Environment.SystemDirectory,CreateNoWindow=true,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true
        };
        cmd.EnvironmentVariables["PSModulePath"]=Path.Combine(Path.GetDirectoryName(shell),"Modules");
        string source;
        using (var reader=new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("Reclaim.ps1")))
            source=reader.ReadToEnd();
        // The only interpolated values are the two fixed-format hex fields inside
        // the installed resource. No user text or command-line arguments enter this script.
        string script="& {\ntry {\n"+source+"\nInvoke-UnsplitReclaim '"+kit.Layout+"' '"+kit.Token+
            "' "+(execute ? "$true" : "$false")+"\n'UNSPLIT-OK'\n} catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }\n}\n\n";
        using (var proc=Process.Start(cmd)) {
            var stdout=proc.StandardOutput.ReadToEndAsync();
            var stderr=proc.StandardError.ReadToEndAsync();
            proc.StandardInput.Write(script);
            proc.StandardInput.Close();
            proc.WaitForExit();
            MigrationKit.Require(proc.ExitCode==0 && stdout.Result.Trim().EndsWith("UNSPLIT-OK",StringComparison.Ordinal),
                "Recovery operation stopped. "+stderr.Result.Trim());
            if (execute) return "";
            var line=stdout.Result.Split('\n').SingleOrDefault(s=>s.StartsWith("PLAN ",StringComparison.Ordinal));
            MigrationKit.Require(line!=null,"Recovery review returned no plan. Keep both installations.");
            return line.Substring(5).Trim();
        }
    }
    static void Ac() {
        MigrationKit.Require(SystemInformation.PowerStatus.PowerLineStatus==PowerLineStatus.Online,"Connect the AC adapter.");
    }
    public static string Apply(MigrationKit kit,MigrationAction action,bool allowPowerChange) {
        using (var mutex=new Mutex(false,@"Global\UnsplitMigration")) {
            if (!mutex.WaitOne(0)) throw new IOException("Another migration is running.");
            try { return ApplyLocked(kit,action,allowPowerChange); }
            finally { mutex.ReleaseMutex(); }
        }
    }
    static string ApplyLocked(MigrationKit kit,MigrationAction action,bool allowPowerChange) {
        bool rollback=action==MigrationAction.Rollback;
        Ac();
        MigrationKit.Require(Progress(kit)=="","A reclamation record exists. Inspect it before any further changes.");
        Inventory pc=Inventory.Scan();
        kit.Check(pc,rollback);
        int slot=Slot(kit);
        if (slot>=0) MigrationKit.Require(Management(kit).Normal,"Return to Manage Mint and restore the menu and image first.");
        bool first=slot<0;
        MigrationKit.Require(first==(action==MigrationAction.Stage),"Migration state changed. Refresh the page.");
        var state=rollback ? CopyState.Absent : kit.Inspect(kit.Folder);
        if (action==MigrationAction.Quarantine) {
            MigrationKit.Require(state==CopyState.Partial && !MigrationKit.Exists(kit.Folder+".incomplete"),
                "Only an incomplete copy can be set aside.");
            Directory.Move(kit.Folder,kit.Folder+".incomplete");
            return "";
        }
        if (action==MigrationAction.Accept)
            MigrationKit.Require(state==CopyState.Returned,"A verified copy and a checked shutdown are required.");
        if (!rollback)
            MigrationKit.Require(state!=CopyState.Unclosed && state!=CopyState.Partial,"Incomplete copy or unclosed session. Inspect before retrying.");
        var esp=pc.Parts[0];
        var nv=new WindowsUefi();
        var boot=new BootEntry(nv,BootEntry.Encode(esp.Id,esp.Start,esp.Size));
        var launch=new BootEntry(nv,BootEntry.Encode(esp.Id,esp.Start,esp.Size,true));
        if (first) slot=boot.Allocate();
        ushort id=(ushort)slot;
        string arm=kit.Folder+".arm";
        if (action==MigrationAction.CheckRecovery || action==MigrationAction.Reclaim) {
            MigrationKit.Require(Accepted(kit) && boot.IsFirst(id) && state==CopyState.Returned &&
                pc.HibernateOff && pc.Free>=42*LinuxUsage.GiB && !MigrationKit.Exists(arm),
                "Keep the verified menu first, return cleanly to Windows and clear pending boots.");
            MigrationKit.Require(MigrationKit.Matches(Path.Combine(kit.Folder,"source-header"),
                MigrationKit.Hash(pc.Parts[4].Ext4Header)+"\n"),"Original Mint changed since migration. Keep both copies.");
            Esp(esp.Id,dir=>kit.Files(dir,false,MigrationAction.Accept));
            Ac();
            return Recovery(kit,action==MigrationAction.Reclaim);
        }
        if (rollback) {
            (launch.Matches(id) ? launch : boot).Remove(id);
            kit.CancelArm(arm);
            Esp(esp.Id,dir=>kit.Files(dir,false,action));
            using (var key=Registry.LocalMachine.OpenSubKey(kit.Journal))
                if ((int)key.GetValue("Hibernate",0)==1 && allowPowerChange && Inventory.Scan().HibernateOff)
                    Run("powercfg.exe","/hibernate on");
            Registry.LocalMachine.DeleteSubKey(kit.Journal);
            return "";
        }
        if (action==MigrationAction.Accept) {
            MigrationKit.Require(pc.HibernateOff,"Hibernation must remain off.");
            Esp(esp.Id,dir=>kit.Files(dir,false,MigrationAction.Retry));
            boot.ReplaceTransient(id,launch);
            boot.Keep(id);
            using (var key=Registry.LocalMachine.OpenSubKey(kit.Journal,true)) {
                key.SetValue("Accepted",1); key.Flush();
            }
            Esp(esp.Id,kit.RetireLauncher);
            return "";
        }
        bool copy=state==CopyState.Absent;
        if (!first && copy) MigrationKit.Require(!Accepted(kit),"The accepted Mint image is missing. Inspect it before staging.");
        Esp(esp.Id,dir=>{
            if (first) {
                MigrationKit.Require(!MigrationKit.Exists(dir) && !MigrationKit.Exists(arm),
                    "An EFI folder or approval already exists. No overwrite.");
                long space=new DriveInfo(Path.GetPathRoot(dir)).AvailableFreeSpace;
                MigrationKit.Require(space>kit.Payload.Sum(x=>x.LongLength)+16*1024*1024,"Not enough EFI space.");
                using (var key=Registry.LocalMachine.CreateSubKey(kit.Journal)) {
                    key.SetValue("Slot",slot);
                    key.SetValue("PairedLoader",kit.Hashes[0]);
                    key.SetValue("MenuHash",kit.Hashes[1]);
                    key.SetValue("Hibernate",!pc.HibernateOff && File.Exists(@"C:\hiberfil.sys") ? 1 : 0);
                    key.Flush();
                }
            }
            if (!pc.HibernateOff) {
                MigrationKit.Require(allowPowerChange,"Hibernation status changed. Confirm before continuing.");
                Run("powercfg.exe","/hibernate off");
            }
            var fresh=Inventory.Scan();
            kit.Check(fresh,false);
            MigrationKit.Require(fresh.HibernateOff,"Windows hibernation could not be confirmed off.");
            if (state==CopyState.Absent)
                MigrationKit.Require(fresh.Free>=170*LinuxUsage.GiB,Inventory.Fit(fresh.Free,170*LinuxUsage.GiB));
            Ac();
            kit.Files(dir,first,action,copy);
        });
        if (state==CopyState.Absent) {
            kit.CancelArm(arm);
            var time=(DateTime.UtcNow-new DateTime(1970,1,1)).Ticks/TimeSpan.TicksPerSecond;
            kit.Arm(arm,time);
        }
        var target=copy ? launch : boot;
        if (!first) target.ReplaceTransient(id,copy ? boot : launch);
        target.Queue(id);
        return "";
    }
}
#endif
