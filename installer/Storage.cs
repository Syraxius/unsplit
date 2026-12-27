// Windows-only inventory. Never mount a partition or request a writable disk handle.
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Management;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;

sealed class LinuxUsage
{
    public long Used, Inodes, Available, Capacity;
    public const long GiB = 1L << 30;
    public long Estimate {
        get { checked { return Used + Math.Max(2 * GiB, Math.Max((Used + 9) / 10, Inodes * 4096)) + 8 * GiB; } }
    }

    static uint Crc32c(byte[] header)
    {
        uint crc = 0xffffffff;
        for (int i = 1024; i < 2044; i++) {
            crc ^= header[i];
            for (int j = 0; j < 8; j++)
                crc = (crc >> 1) ^ ((crc & 1) != 0 ? 0x82f63b78u : 0u);
        }
        return crc;
    }

    // Only a size estimate. Never infer a distribution or filesystem integrity from this header.
    public static LinuxUsage Parse(byte[] h, long length)
    {
        if (length < 4096 || h.Length != 4096 || !BitConverter.IsLittleEndian)
            throw new InvalidDataException("Incomplete partition header.");
        Func<int,uint> field = off => BitConverter.ToUInt32(h, 1024 + off);
        uint features = field(0x60), ro = field(0x64);
        if (BitConverter.ToUInt16(h, 1024 + 0x38) != 0xef53 || (features & 0x40) == 0 ||
            (features & ~0x22c2u) != 0 || (ro & 0x200) != 0 || field(0x18) > 2 ||
            field(0x1c) != field(0x18) || (field(0x5c) & 4) == 0 ||
            BitConverter.ToUInt16(h, 1024 + 0x3a) != 1 || field(0xe8) != 0)
            throw new InvalidDataException("Requires a clean, supported ext4 filesystem.");
        if ((ro & 0x400) == 0 || h[1024 + 0x175] != 1 || field(0x3fc) != Crc32c(h))
            throw new InvalidDataException("Missing or invalid ext4 metadata checksum.");
        bool wide = (features & 0x80) != 0;
        ulong blocks = field(4), free = field(12), reserved = field(8);
        if (wide) {
            blocks |= (ulong)field(0x150) << 32;
            reserved |= (ulong)field(0x154) << 32;
            free |= (ulong)field(0x158) << 32;
        }
        long blockSize = 1024L << (int)field(0x18);
        if (free >= blocks || reserved>blocks || blocks > (ulong)(length / blockSize) || field(16) >= field(0) ||
            field(0) > blocks * (ulong)(blockSize / 128))
            throw new InvalidDataException("Ext4 counters are outside the partition.");
        return new LinuxUsage { Used = (long)(blocks - free) * blockSize, Inodes = field(0) - field(16), Capacity=(long)blocks*blockSize,
            Available=free>reserved ? (long)(free-reserved)*blockSize : 0 };
    }

    public static LinuxUsage Image(FileStream file)
    {
        byte[] h = new byte[4096];
        file.Position = 0;
        int pos = 0;
        while (pos < h.Length) {
            int n = file.Read(h, pos, h.Length - pos);
            if (n == 0) throw new InvalidDataException("Incomplete image.");
            pos += n;
        }
        return Parse(h, file.Length);
    }
}

sealed class Inventory
{
    public const string Linux = "0fc63daf-8483-4772-8e79-3d69d8477de4";
    public const string Esp = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b";
    public const string Recovery = "de94bba4-06d1-4d40-a16a-bfd50179d6ac";
    public const string Data = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7";
    const string Storage = @"root\Microsoft\Windows\Storage";
    public long Free = -1, EfiFree = -1, DiskSize;
    public Guid DiskId;
    public long Sector;
    public string Volume = "", Encryption = "Unknown", SecureBoot = "Unknown", FileSystem = "Unknown";
    public bool Healthy, SupportedDisk, Windows11, Admin;
    public bool? HibernationEnabled;
    public bool HibernateOff { get { return HibernationEnabled==false; } }
    public bool HasExternalKey;
#if OWNER_KEY
    public bool HasRecoveryPassword, HasTpmProtector, UsesXts, ActiveTpm2;
    internal Guid[] RecoveryIds=new Guid[0];
    internal static bool EnabledTpm2(string spec,object enabled,object active) {
        return spec!=null && spec.Split(',')[0].Trim()=="2.0" &&
            Equals(enabled,true) && Equals(active,true);
    }
    // A registered Windows protector can outlive the TPM it was paired with.
    // Check the device separately. Only the signed boot can test policy release.
    static bool CheckTpm2() {
        int count=0;
        bool enabled=false;
        Query(@"root\CIMV2\Security\MicrosoftTpm",
            "SELECT SpecVersion, IsEnabled_InitialValue, IsActivated_InitialValue FROM Win32_Tpm", t=>{
                count++;
                enabled=EnabledTpm2(t["SpecVersion"] as string,t["IsEnabled_InitialValue"],t["IsActivated_InitialValue"]);
            });
        return count==1 && enabled;
    }
#endif
    public long WindowsSku;
    // PRODUCT_CORE_N, COUNTRYSPECIFIC, SINGLELANGUAGE and CORE. The display
    // name is localized. This says nothing about current protector state.
    internal bool WindowsHome { get { return WindowsSku>=98 && WindowsSku<=101; } }
    internal string NativeEncryptionMessage() {
        switch (Encryption) {
            case "Decrypted": return "C: is unencrypted.";
            case "BitLocker protected":
                return WindowsHome ? "Device Encryption is on. Keep it enabled. This installer can’t unlock C:."
                                   : "BitLocker is on. Keep it enabled. This installer can’t unlock C:.";
            case "Encrypted or changing": return "C: is changing encryption state or protection is suspended. Check Windows first.";
            default: return "Unsplit couldn’t verify drive encryption. Check Windows first.";
        }
    }
    static Guid[] ProtectorIds(ManagementObject volume,uint type) {
        using(var filter=volume.GetMethodParameters("GetKeyProtectors")) {
            filter["KeyProtectorType"]=type;
            using(var keys=volume.InvokeMethod("GetKeyProtectors",filter,null)) {
                string[] ids=keys["VolumeKeyProtectorID"] as string[];
                if(Number(keys,"ReturnValue")!=0 || ids==null)return new Guid[0];
                var result=ids.Select(id=>Guid.Parse(id)).ToArray();
                return result.Contains(Guid.Empty) || result.Distinct().Count()!=result.Length ?
                    new Guid[0] : result;
            }
        }
    }
    internal static string EncryptionState(long conversion,long percent,long protection) {
        if (conversion==0 && percent==0 && protection==0) return "Decrypted";
        if (conversion==1 && percent==100 && protection==1) return "BitLocker protected";
        return "Encrypted or changing";
    }
    public bool Example = false;
    public int OS = -1, DiskNumber = -1;
    public readonly List<Part> Parts = new List<Part>();
#if !NATIVE_ISO
    public readonly List<string> Images = new List<string>();
    public readonly List<string> Exportable = new List<string>();
#endif
    public string Problem = "";

    public sealed class Part
    {
        public Guid Id;
        public long Number;
        public bool SystemPartition, Mounted;
        public long Start, Size;
        public string Type, Issue;
        public LinuxUsage Usage;
        public byte[] Ext4Header;
        public override string ToString() {
            return "Linux partition at " + Space(Start) + "   /   " + Space(Size) +
                (Usage == null ? "   /   Unverified" : "   /   ext4");
        }
    }

    public static string Space(long value) {
        return value < 0 ? "Unknown" : (value / (double)LinuxUsage.GiB).ToString("N1", CultureInfo.InvariantCulture) + " GiB";
    }
#if !NATIVE_ISO
    public static string Fit(long free, long needed) {
        if (needed <= 0) throw new ArgumentOutOfRangeException("needed");
        if (free < 0) return "Windows free space is unknown.";
        if (free >= needed) return "Fits the estimate with " + Space(free-needed) + " left.";
        return "Free at least " + ((needed-free-1) / LinuxUsage.GiB + 1) + " GiB more on Windows.";
    }

    public string Layout(Part source) {
        int i = Parts.IndexOf(source);
        if (OS < 0 || OS >= Parts.Count || i < 0 || i == OS || source.Type != Linux || source.SystemPartition)
            return "Unsupported selection. Keep all partitions.";
        if (i < OS)
            return "Linux is before Windows. Its space cannot extend the beginning of the Windows volume. Keep it separate.";

        // Physical offsets determine reachability. Partition numbers and Linux
        // type IDs do not establish ownership or authorization to remove anything.
        long end = Parts[OS].Start + Parts[OS].Size;
        int count = 0;
        bool recovery = false;
        for (int n = OS + 1; n <= i; n++) {
            var part = Parts[n];
            if (part.Start != end)
                return "A gap separates these partitions. This preview preserves unallocated space. Keep the current layout.";
            if (part.SystemPartition)
                return "A system partition blocks expansion. Keep the current layout.";
            if (part.Type == Linux) count++;
            else if (part.Type == Recovery && n == OS + 1) recovery = true;
            else return "Another partition blocks expansion. Keep all partitions and any OEM recovery data.";
            end += part.Size;
        }
        if (count > 1)
            return "This selection alone cannot extend Windows. Reaching it would require verifying all " + count +
                " contiguous Linux partitions individually" + (recovery ? " and relocating a recovery partition" : "") +
                ". Multiple migrations are unsupported. Keep all partitions.";
        if (recovery)
            return "A recovery partition separates Windows and Linux. Preserve both until the registered recovery environment is verified.";
        return "Linux directly follows Windows. Its space could extend Windows after migration and verification. Keep it for rollback.";
    }
    public IEnumerable<string> Checks() {
        if (Problem.Length > 0) yield return Problem;
        if (!Windows11) yield return "Windows 11 x64 could not be confirmed.";
        if (!SupportedDisk) yield return "A basic GPT disk with one EFI partition is required.";
        if (!Healthy || FileSystem != "NTFS") yield return "Healthy NTFS with a clear dirty flag could not be confirmed.";
        if (!HibernateOff) yield return "Hibernation or Fast Startup may be enabled.";
        if (Encryption != "Decrypted") yield return "Windows encryption is enabled or unknown.";
        if (SecureBoot != "Off") yield return "Secure Boot is on or unknown. Keep firmware settings unchanged.";
        if (EfiFree < 0) yield return "Free EFI space is unknown.";
        if (EfiFree >= 0 && EfiFree < 162L * 1024 * 1024) yield return "EFI space is below the minimum planning budget.";
    }

#endif
#if !NATIVE_ISO || UI_TESTS
    public static Inventory Sample() {
        long g = LinuxUsage.GiB;
        var r = new Inventory { Free = 128*g, EfiFree = 380L<<20, Volume = "C:", Example = true,
            Encryption = "Decrypted", SecureBoot = "Off", FileSystem = "NTFS", Healthy = true,
            HibernationEnabled = false, SupportedDisk = true, Windows11 = true, OS = 1, DiskSize = 500*g };
        r.Parts.Add(new Part { Type = Esp, Start = 1L<<20, Size = g/2 });
        r.Parts.Add(new Part { Type = Data, Start = g, Size = 325*g });
        r.Parts.Add(new Part { Type = Recovery, Start = 326*g, Size = g });
        r.Parts.Add(new Part { Type = Linux, Start = 327*g, Size = 150*g,
            Usage = new LinuxUsage { Used = 80*g, Inodes = 530000 } });
#if !NATIVE_ISO
        r.Images.Add("Example Mint image    /    128.0 GiB    /    80.0 GiB used");
#endif
        return r;
    }

#endif
    public void Validate() {
        long end = 0;
        if (Parts.Count < 2 || Parts.Count > 128 || OS < 0 || OS >= Parts.Count ||
            Parts[OS].Type != Data || Free < 0 || Free > Parts[OS].Size)
            throw new InvalidDataException("Unsupported Windows partition.");
        foreach (Part p in Parts) {
            if (p.Start <= 0 || p.Start < end || p.Size < 512 || p.Start % 512 != 0 ||
                p.Size % 512 != 0 || p.Start > DiskSize - p.Size)
                throw new InvalidDataException("Invalid or overlapping partitions.");
            end = p.Start + p.Size;
        }
    }

    static long Number(ManagementBaseObject item, string key) {
        object value = item[key];
        if (value == null) throw new InvalidDataException("Missing storage field.");
        return Convert.ToInt64(value, CultureInfo.InvariantCulture);
    }
    static void Query(string path, string query, Action<ManagementObject> visit) {
        var scope = new ManagementScope(path);
        if (path.EndsWith("MicrosoftVolumeEncryption", StringComparison.Ordinal) ||
            path.EndsWith("MicrosoftTpm", StringComparison.Ordinal))
            scope.Options.Authentication = AuthenticationLevel.PacketPrivacy;
        using (var search = new ManagementObjectSearcher(scope, new ObjectQuery(query)))
        using (var results = search.Get()) {
            foreach (ManagementObject obj in results) using (obj) visit(obj);
        }
    }
    static string Letter(ManagementBaseObject item) {
        object value = item["DriveLetter"];
        return value == null ? "" : Convert.ToChar(value).ToString().ToUpperInvariant();
    }
    static long EfiSpace(ManagementObject p) {
        try {
            using (var list = p.GetRelated("MSFT_Volume")) {
                if (list.Count != 1) return -1;
                foreach (ManagementObject v in list) using (v) {
                    long free = Number(v, "SizeRemaining");
                    return (string)v["FileSystem"] == "FAT32" && free >= 0 && free <= Number(p, "Size") ? free : -1;
                }
            }
        } catch (Exception) { }
        return -1;
    }

    void InspectDisk(string drive) {
        long disk = -1, os = -1;
        Query(Storage, "SELECT * FROM MSFT_Partition", p => {
            if (Letter(p) != drive) return;
            if (disk != -1) throw new InvalidDataException("Ambiguous Windows disk.");
            disk = Number(p, "DiskNumber");
            os = Number(p, "PartitionNumber");
        });
        if (disk < 0 || disk > 65535) throw new InvalidDataException("No Windows disk.");
        DiskNumber = (int)disk;
        bool diskOk = false, volumeOk = false, clean = false;
        long count = 0, sector = 0;
        Query(Storage, "SELECT * FROM MSFT_Disk WHERE Number=" + disk, d => {
            if (Number(d, "PartitionStyle") != 2 || !Equals(d["IsOffline"], false))
                throw new InvalidDataException("Only online GPT disks are supported.");
            DiskSize = Number(d, "Size");
            sector = Number(d, "LogicalSectorSize");
            Sector = sector;
            Guid.TryParse(d["Guid"] as string, out DiskId);
            count = Number(d, "NumberOfPartitions");
            diskOk = Number(d, "HealthStatus") == 0 && Equals(d["IsReadOnly"], false);
        });
        Part system = null;
        Query(Storage, "SELECT * FROM MSFT_Partition WHERE DiskNumber=" + disk, p => {
            var item = new Part { Start = Number(p, "Offset"), Size = Number(p, "Size"),
                                  Type = Guid.Parse((string)p["GptType"]).ToString("D") };
            item.Number = Number(p,"PartitionNumber");
            Guid.TryParse(p["Guid"] as string, out item.Id);
            if(item.Type==Linux) {
                var paths=p["AccessPaths"] as string[];
                item.Mounted=Letter(p).Trim('\0')!="" || (paths!=null && paths.Any(v=>!String.IsNullOrEmpty(v)));
            }
            item.SystemPartition = Equals(p["IsSystem"],true);
            if (item.Number == os && Letter(p) == drive) system = item;
            if (item.Type == Esp && Equals(p["IsSystem"], true)) EfiFree = EfiSpace(p);
            Parts.Add(item);
        });
        Parts.Sort((a,b) => a.Start.CompareTo(b.Start));
        OS = Parts.IndexOf(system);
        Validate();
        SupportedDisk = Parts.Count == count && Parts.Count(p => p.Type == Esp) == 1 &&
                        (sector == 512 || sector == 4096);
        Query(Storage, "SELECT * FROM MSFT_Volume", v => {
            if (Letter(v) == drive) volumeOk = Number(v, "HealthStatus") == 0;
        });
        try {
            Query(@"root\CIMV2", "SELECT DirtyBitSet FROM Win32_Volume WHERE DriveLetter='" + Volume + "'",
                v => clean = Equals(v["DirtyBitSet"], false));
        } catch (Exception) { }
        Healthy = diskOk && volumeOk && clean;
        foreach (var p in Parts.Where(p => p.Type == Linux)) {
            if (!Admin) p.Issue = "Run Unsplit as administrator to read the ext4 header.";
            else if (!SupportedDisk || p.Start % 4096 != 0 || p.Size < 4096)
                p.Issue = "Outside the supported disk layout.";
            else try {
                p.Ext4Header = Header((int)disk, p.Start);
                p.Usage = LinuxUsage.Parse(p.Ext4Header, p.Size);
            } catch (InvalidDataException e) { p.Issue = e.Message; }
              catch (Exception) { p.Issue = "The ext4 header could not be read."; }
        }
    }

    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool GetVolumeNameForVolumeMountPoint(string mount, StringBuilder path, uint length);

    internal static bool MatchesEfiVolume(string volume,string[] paths,bool system,Guid type,Guid actual,Guid expected) {
        // mountvol /S can create a DOS device without setting MSFT_Partition.DriveLetter.
        // Compare the volume GUID path to AccessPaths, and independently check the GPT GUID.
        return system && type==new Guid(Esp) && expected!=Guid.Empty && actual==expected &&
            volume!=null && Regex.IsMatch(volume,@"^\\\\\?\\Volume\{[0-9a-fA-F-]{36}\}\\\z") &&
            paths!=null && paths.Contains(volume,StringComparer.OrdinalIgnoreCase);
    }

    public static bool MatchesSystemPartition(string drive, Guid id) {
        if (!Regex.IsMatch(drive,"^[D-Z]$")) return false;
        var volume=new StringBuilder(128);
        if (!GetVolumeNameForVolumeMountPoint(drive+@":\",volume,(uint)volume.Capacity))
            throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        int matches=0;
        Query(Storage, "SELECT * FROM MSFT_Partition", p => {
            Guid type,actual;
            if (Guid.TryParse(p["GptType"] as string,out type) && Guid.TryParse(p["Guid"] as string,out actual) &&
                MatchesEfiVolume(volume.ToString(),p["AccessPaths"] as string[],Equals(p["IsSystem"],true),
                                 type,actual,id)) matches++;
        });
        return matches==1;
    }

    public static Inventory Scan() {
        var r = new Inventory();
        string root = Path.GetPathRoot(Environment.SystemDirectory).ToUpperInvariant();
        if (!Regex.IsMatch(root, @"^[A-Z]:\\$")) throw new InvalidDataException("Missing Windows drive.");
        var info = new DriveInfo(root);
        r.Volume = root.Substring(0, 2);
        r.Free = info.AvailableFreeSpace;
        r.FileSystem = info.DriveFormat;
        using (var id = WindowsIdentity.GetCurrent())
            r.Admin = new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator);
        try {
            Query(@"root\CIMV2", "SELECT BuildNumber,ProductType,OperatingSystemSKU FROM Win32_OperatingSystem", w => {
                r.Windows11 = Environment.Is64BitOperatingSystem && Number(w,"BuildNumber") >= 22000 && Number(w,"ProductType") == 1;
                r.WindowsSku=Number(w,"OperatingSystemSKU");
            });
            r.InspectDisk(root.Substring(0,1));
        } catch (Exception) {
            r.Problem = "Storage details unavailable. Windows free space is still shown.";
            r.Parts.Clear(); r.OS = -1; r.SupportedDisk = false; r.Healthy = false; r.EfiFree = -1;
        }
        try {
            Query(@"root\CIMV2\Security\MicrosoftVolumeEncryption",
                  "SELECT * FROM Win32_EncryptableVolume WHERE DriveLetter='" + r.Volume + "'", v => {
                using (var input = v.GetMethodParameters("GetConversionStatus"))
                using (var status = v.InvokeMethod("GetConversionStatus", input, null))
                using (var protection = v.InvokeMethod("GetProtectionStatus", null, null)) {
                    if (Number(status,"ReturnValue")!=0 || Number(protection,"ReturnValue")!=0) return;
                    r.Encryption=EncryptionState(Number(status,"ConversionStatus"),
                        Number(status,"EncryptionPercentage"),Number(protection,"ProtectionStatus"));
                    if (r.Encryption!="BitLocker protected") return;
                    // Query IDs only. Neither the key nor a recovery password is requested.
                    r.HasExternalKey=ProtectorIds(v,2).Length!=0;
#if OWNER_KEY
                    r.HasTpmProtector=ProtectorIds(v,1).Length!=0;
                    r.RecoveryIds=ProtectorIds(v,3);
                    r.HasRecoveryPassword=r.RecoveryIds.Length!=0;
                    using(var method=v.InvokeMethod("GetEncryptionMethod",null,null)) {
                        if(Number(method,"ReturnValue")!=0)return;
                        long encryption=Number(method,"EncryptionMethod");
                        r.UsesXts=encryption==6 || encryption==7;
                    }
                    if(r.HasTpmProtector && r.HasRecoveryPassword)r.ActiveTpm2=CheckTpm2();
#endif
                }
            });
        } catch (Exception) { }
        try {
            var value = Registry.GetValue(@"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\SecureBoot\State",
                                           "UEFISecureBootEnabled", null);
            r.SecureBoot = Equals(value, 0) ? "Off" : Equals(value, 1) ? "On" : "Unknown";
            object hibernate=Registry.GetValue(@"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\Power",
                                         "HibernateEnabled", null);
            if (Equals(hibernate,1)) r.HibernationEnabled=true;
            if (Equals(hibernate,0)) {
                try { File.GetAttributes(Path.Combine(root, "hiberfil.sys")); }
                catch (FileNotFoundException) { r.HibernationEnabled=false; }
            }
        } catch (Exception) { }
#if !NATIVE_ISO
        try { r.Images.AddRange(FindImages(root, r.Exportable)); }
        catch (Exception) { r.Images.Add("Image inventory unavailable."); }
#endif
        return r;
    }

#if !NATIVE_ISO
    public static IEnumerable<string> FindImages(string root, List<string> exportable = null) {
        foreach (string dir in Directory.EnumerateDirectories(root, "Unsplit-*").Take(64)) {
            if (!Regex.IsMatch(Path.GetFileName(dir), @"^Unsplit-[0-9a-fA-F]{64}$")) continue;
            string status;
            try {
                if ((File.GetAttributes(dir) & FileAttributes.ReparsePoint) != 0) continue;
                string file = Path.Combine(dir, "mint.ext4");
                if (Directory.EnumerateFileSystemEntries(dir, "active09").Any())
                    status = "Unclosed session. Leave the marker in place.";
                else if ((File.GetAttributes(file) & (FileAttributes.ReparsePoint | FileAttributes.Directory)) != 0)
                    status = "Unsupported image path.";
                else using (var stream = MintMedia.OpenImage(file)) {
                    var u = LinuxUsage.Image(stream);
                    status = Space(stream.Length) + " limit    /    " + Space(u.Available) + " available to Mint (estimate)";
                    if (exportable != null) exportable.Add(file);
                }
            } catch (Exception) { status = "Image missing, busy or unverified."; }
            yield return "Mint " + Path.GetFileName(dir).Substring(8,8) + "    /    " + status;
        }
    }

#endif
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern SafeFileHandle CreateFile(string name, uint access, uint share, IntPtr security, uint mode, uint flags, IntPtr template);
    [DllImport("kernel32.dll")] static extern bool SetFilePointerEx(SafeFileHandle h, long offset, IntPtr pos, uint method);
    [DllImport("kernel32.dll")] static extern bool ReadFile(SafeFileHandle h, IntPtr buf, uint n, out uint read, IntPtr overlap);
    [DllImport("kernel32.dll")] static extern IntPtr VirtualAlloc(IntPtr address, UIntPtr size, uint allocation, uint protect);
    [DllImport("kernel32.dll")] static extern bool VirtualFree(IntPtr address, UIntPtr size, uint free);
    // Hold a read-only handle without mounting the source. Match the approved
    // ext4 superblock before exporting bytes and again at the end.
    internal string CopyOfflineRoot(Part p,string target) {
        if(!Admin || Example || !SupportedDisk || DiskNumber<0 || !Parts.Contains(p) || p.Type!=Linux ||
           p.Mounted || p.SystemPartition || p.Id==Guid.Empty || p.Usage==null || p.Ext4Header==null ||
           p.Start<0 || p.Start>DiskSize-p.Size || p.Usage.Capacity>p.Size || p.Usage.Capacity%4096!=0)
            throw new IOException("Select an offline ext4 partition on the Windows disk.");
        const int chunk=4<<20;
        using(var h=CreateFile(@"\\.\PhysicalDrive"+DiskNumber,0x80000000,3,IntPtr.Zero,3,0,IntPtr.Zero)) {
            if(h.IsInvalid || !SetFilePointerEx(h,p.Start,IntPtr.Zero,0))throw new IOException("Cannot read the Linux partition.");
            IntPtr memory=VirtualAlloc(IntPtr.Zero,(UIntPtr)chunk,0x3000,4);
            if(memory==IntPtr.Zero)throw new IOException("Cannot allocate a read buffer.");
            try {
                var buffer=new byte[chunk];
                var remaining=p.Usage.Capacity;
                using(var hash=System.Security.Cryptography.SHA256.Create())
                using(var file=new FileStream(target,FileMode.CreateNew,FileAccess.Write,FileShare.None,chunk)) {
                    while(remaining>0) {
                        uint read,requested=(uint)Math.Min(chunk,remaining);
                        if(!ReadFile(h,memory,requested,out read,IntPtr.Zero) || read!=requested)
                            throw new IOException("Incomplete read. No installation was published.");
                        Marshal.Copy(memory,buffer,0,(int)read);
                        if(remaining==p.Usage.Capacity && !buffer.Take(4096).SequenceEqual(p.Ext4Header))
                            throw new IOException("The source changed.");
                        hash.TransformBlock(buffer,0,(int)read,buffer,0);
                        file.Write(buffer,0,(int)read);
                        remaining-=read;
                    }
                    file.Flush(true);
                    hash.TransformFinalBlock(buffer,0,0);
                    if(!Header(DiskNumber,p.Start).SequenceEqual(p.Ext4Header)) throw new IOException("The source changed during copying.");
                    return BitConverter.ToString(hash.Hash).Replace("-","").ToLowerInvariant();
                }
            } finally { VirtualFree(memory,UIntPtr.Zero,0x8000); }
        }
    }
    static byte[] Header(int disk, long start) {
        using (var h = CreateFile(@"\\.\PhysicalDrive" + disk, 0x80000000, 3, IntPtr.Zero, 3, 0, IntPtr.Zero)) {
            if (h.IsInvalid || !SetFilePointerEx(h, start, IntPtr.Zero, 0)) throw new IOException();
            var memory = VirtualAlloc(IntPtr.Zero, (UIntPtr)4096, 0x3000, 4);
            if (memory == IntPtr.Zero) throw new IOException();
            try {
                uint n;
                if (!ReadFile(h, memory, 4096, out n, IntPtr.Zero) || n != 4096) throw new IOException();
                byte[] data = new byte[4096];
                Marshal.Copy(memory, data, 0, data.Length);
                return data;
            } finally { VirtualFree(memory, UIntPtr.Zero, 0x8000); }
        }
    }
}
