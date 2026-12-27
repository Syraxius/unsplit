using System;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Win32;

// Called only by the elevated Windows side, just before an explicit restart.
// A request is a short-lived intent. It never certifies a clean shutdown.
internal static class RestartRequest {
    static string Clock(DateTime utc) {
        using(var machine=RegistryKey.OpenBaseKey(RegistryHive.LocalMachine,RegistryView.Registry64))
        using(var zone=machine.OpenSubKey(@"SYSTEM\CurrentControlSet\Control\TimeZoneInformation")) {
            if(zone==null)throw new IOException("Cannot check the Windows clock.");
            object universal=zone.GetValue("RealTimeIsUniversal",0);
            if(Equals(universal,1))return "U+000";
            object bias=zone.GetValue("ActiveTimeBias");
            if(!Equals(universal,0) || !(bias is int) ||
               (int)bias != -TimeZoneInfo.Local.GetUtcOffset(utc).TotalMinutes)
                throw new IOException("Check the Windows clock and time zone before switching.");
            return "L"+((int)bias).ToString("+000;-000;+000",CultureInfo.InvariantCulture);
        }
    }

    internal static byte[] Encode(Guid partition,Guid image,DateTime utc,Guid nonce,ushort slot,string clock) {
        if(partition==Guid.Empty || image==Guid.Empty || nonce==Guid.Empty || utc.Kind!=DateTimeKind.Utc ||
           slot<0x100 || slot>0x1ff || !Regex.IsMatch(clock,@"\A(U\+000|L[+-][0-9]{3})\z") ||
           clock=="L-000" || Int32.Parse(clock.Substring(2),CultureInfo.InvariantCulture)>840)
            throw new ArgumentException("Invalid disk, installation, switch, slot or clock.");
        return Encoding.ASCII.GetBytes("Unsplit-2 "+partition.ToString("D")+" "+image.ToString("N")+" "+
             utc.ToFileTimeUtc().ToString("D18",CultureInfo.InvariantCulture)+" "+nonce.ToString("N")+" "+
             slot.ToString("x4",CultureInfo.InvariantCulture)+" "+clock+"\n");
    }

    static bool? AgentRestart() {
        var type=Type.GetTypeFromProgID("Microsoft.Update.SystemInfo",true);
        object info=Activator.CreateInstance(type);
        try {
            object pending=type.InvokeMember("RebootRequired",System.Reflection.BindingFlags.GetProperty,
                                             null,info,null);
            return pending as bool?;
        } finally { Marshal.FinalReleaseComObject(info); }
    }
    static bool ServicingRestart() {
        using(var machine=RegistryKey.OpenBaseKey(RegistryHive.LocalMachine,RegistryView.Registry64)) {
            foreach(string path in new[]{
                @"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending",
                @"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootInProgress",
                @"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\PackagesPending",
                @"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired"}) {
                using(var k=machine.OpenSubKey(path)) if(k!=null) return true;
            }
            return false;
        }
    }
    internal static void CheckUpdates() { CheckUpdates(ServicingRestart,AgentRestart); }
    internal static void CheckUpdates(Func<bool> servicing,Func<bool?> agent) {
        const string unknown="Cannot verify Windows updates. Run Unsplit from the signed-in Windows desktop.";
        bool? pending;
        try {
            // Servicing can require a reboot even when WUA reports false.
            // A remote logon may also lack access to the WUA COM server.
            pending=servicing()?(bool?)true:agent();
        } catch(Exception e) {
            throw new IOException(unknown,e);
        }
        if(!pending.HasValue)throw new IOException(unknown);
        if(pending.Value)throw new InvalidOperationException("Finish Windows updates and restart into Windows before switching to Linux.");
    }

    // The durable journal outlives firmware consumption and a failed readback.
    // Only restart.req authorizes a boot. Only a matching ext4 receipt proves
    // the image was checked, never the subsequent NTFS or BitLocker close.
    static string Read(string dir,Guid partition,Guid image,out ushort slot) {
        var path=Path.Combine(dir,"switch");
        if(!MigrationKit.Exists(path) || new FileInfo(path).Length!=143)
            throw new InvalidDataException("Missing or incomplete switch record.");
        string text=Encoding.ASCII.GetString(File.ReadAllBytes(path));
        var f=text.TrimEnd('\n').Split(' ');
        Guid nonce;
        long ticks;
        if(f.Length!=7 || !Int64.TryParse(f[3],NumberStyles.None,CultureInfo.InvariantCulture,out ticks) ||
           ticks<=116444736000000000L || !Guid.TryParseExact(f[4],"N",out nonce) ||
           !UInt16.TryParse(f[5],NumberStyles.HexNumber,CultureInfo.InvariantCulture,out slot))
            throw new InvalidDataException("Unexpected switch record.");
        byte[] canonical;
        try { canonical=Encode(partition,image,DateTime.FromFileTimeUtc(ticks),nonce,slot,f[6]); }
        catch(ArgumentException e) { throw new InvalidDataException("Invalid switch record.",e); }
        if(text!=Encoding.ASCII.GetString(canonical))throw new InvalidDataException("Switch identity changed.");
        return text;
    }
    internal static bool Ext4Checked(string dir,Guid partition,Guid image) {
        var closed=Path.Combine(dir,"closed");
        if(!MigrationKit.Exists(closed))return false;
        ushort ignored;
        var record=Read(dir,partition,image,out ignored);
        if(MigrationKit.Exists(Path.Combine(dir,"restart.req")) ||
           !MigrationKit.Matches(closed,"ext4-checked "+record))
            throw new IOException("The filesystem check belongs to a different switch.");
        return true;
    }
    internal static string ExpectedProof(string dir,Guid partition,Guid image) {
        if(!Ext4Checked(dir,partition,image)) {
            if(MigrationKit.Exists(Path.Combine(dir,"switch")) || MigrationKit.Exists(Path.Combine(dir,"restart.req")))
                throw new IOException("Review the pending switch first.");
            return null;
        }
        ushort ignored;
        return MigrationKit.Hash(Encoding.ASCII.GetBytes(Read(dir,partition,image,out ignored)))+"\n";
    }
    internal static void CheckProof(string path,string expected) {
        if(expected==null && !MigrationKit.Exists(path))return;
        if(!MigrationKit.Matches(path,expected??new string('0',64)+"\n"))
            throw new IOException("The final EFI shutdown record is missing or stale. Keep both records for review.");
    }
    // Protected qualification guests have an independent serial capture.
    // The operator supplies the original complete run. This binds the final
    // close to this switch. It cannot authenticate a fabricated transcript.
    internal static void CheckFinalClose(string dir,Guid partition,Guid image,string serial) {
        if(!Ext4Checked(dir,partition,image)) {
            if(serial!=null || MigrationKit.Exists(Path.Combine(dir,"switch")))
                throw new IOException("Review the previous switch first.");
            return;
        }
        ushort ignored;
        CheckCapture(Read(dir,partition,image,out ignored),serial);
    }
    internal static void CheckCapture(string record,string serial) {
        var expected="UNSPLIT-CLOSED "+MigrationKit.Hash(Encoding.ASCII.GetBytes(record));
        if(String.IsNullOrEmpty(serial) || serial.Length>4194304 || serial.Contains("STOP") ||
           serial.Contains("Power-off blocked") || serial.Contains("Kernel panic"))
            throw new IOException("Supply the complete successful shutdown capture for this switch.");
        int boot=serial.IndexOf("Kernel is locked down from EFI Secure Boot",StringComparison.Ordinal);
        int close=serial.IndexOf("UNSPLIT-CLOSED",StringComparison.Ordinal);
        if(boot<0 || boot!=serial.LastIndexOf("Kernel is locked down from EFI Secure Boot",StringComparison.Ordinal) ||
           close<=boot || close!=serial.LastIndexOf("UNSPLIT-CLOSED",StringComparison.Ordinal) ||
           !Regex.IsMatch(serial,"(?m)^"+expected+@"\r?\n"))
            throw new IOException("Missing or mismatched final storage closure. Preserve the previous switch.");
    }
    internal static void Arm(Guid partition,Guid image,ushort slot,Action queue,Action<ushort> undo) {
        CheckUpdates();
        string dir=@"C:\UnsplitOS-"+image.ToString("N");
        NativeSetup.Owned(dir);
        var utc=DateTime.UtcNow;
        Publish(dir,partition,image,Encode(partition,image,utc,Guid.NewGuid(),slot,Clock(utc)),queue,undo);
    }
    internal static void Cancel(string dir,Guid partition,Guid image,Action<ushort> cancelNext) {
        ushort slot;
        var intent=Read(dir,partition,image,out slot);
        string path=Path.Combine(dir,"restart.req");
        if(MigrationKit.Exists(Path.Combine(dir,"closed")))
            throw new IOException("This switch already has a filesystem receipt.");
        if(MigrationKit.Exists(path)) {
            if(!MigrationKit.Matches(path,intent))throw new IOException("Unexpected restart request.");
            File.Delete(path);
        }
        // If cancellation fails mid-operation the boot is inert and switch
        // still identifies the exact transient slot for a subsequent retry.
        cancelNext(slot);
        var journal=Path.Combine(dir,"switch");
        if(!MigrationKit.Matches(journal,intent) || MigrationKit.Exists(path))
            throw new IOException("The restart request changed.");
        File.Delete(journal);
    }
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern bool MoveFileEx(string from,string to,uint flags);
    internal static void PublishRecord(string path,byte[] data,Action<string,byte[]> write=null) {
        // Same-directory, non-replacing rename. Publication follows durable
        // bytes and readback. A crash before rename leaves no live request.
        string temp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
        (write??MigrationKit.Create)(temp,data);
        if(!MigrationKit.Matches(temp,Encoding.ASCII.GetString(data)))
            throw new IOException("Incomplete journal write.");
        if(Environment.OSVersion.Platform==PlatformID.Win32NT) {
            const uint WriteThrough=8; // MOVEFILE_WRITE_THROUGH, no replace or cross-volume copy
            if(!MoveFileEx(temp,path,WriteThrough))
                throw new IOException("Cannot publish the switch record.",new System.ComponentModel.Win32Exception());
        } else File.Move(temp,path); // Unprivileged Mono tests
        if(!MigrationKit.Matches(path,Encoding.ASCII.GetString(data)))
            throw new IOException("Failed journal publication.");
    }
    internal static void Publish(string dir,Guid partition,Guid image,byte[] data,Action queue,Action<ushort> undo) {
        string path=Path.Combine(dir,"restart.req"),journal=Path.Combine(dir,"switch");
        if(MigrationKit.Exists(path))throw new IOException("Another switch is pending.");
        if(Ext4Checked(dir,partition,image)) {
            File.Delete(Path.Combine(dir,"closed"));
            File.Delete(journal);
        }
        if(MigrationKit.Exists(journal))throw new IOException("Review the pending switch first.");
        PublishRecord(journal,data);
        ushort slot;
        var intent=Read(dir,partition,image,out slot);
        if(intent!=Encoding.ASCII.GetString(data))throw new IOException("Switch record changed.");
        PublishRecord(path,data);
        try { queue(); }
        catch {
            if(MigrationKit.Matches(journal,intent))Cancel(dir,partition,image,undo);
            throw;
        }
    }
}
