using System;
using System.IO;
using System.ComponentModel;
using System.Diagnostics;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;

// Only this adapter talks to firmware. The same sequencing logic is tested against a dictionary.
interface IUefi {
    byte[] Read(string name);
    void Write(string name, byte[] value);
}

sealed partial class WindowsUefi : IUefi {
    const string Global = "{8BE4DF61-93CA-11D2-AA0D-00E098032B8C}";
    [StructLayout(LayoutKind.Sequential, Pack=4)]
    struct Privilege { public uint Count; public long Luid; public uint Attributes; }
    [DllImport("advapi32.dll", SetLastError=true)]
    static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);
    [DllImport("advapi32.dll", SetLastError=true, CharSet=CharSet.Unicode)]
    static extern bool LookupPrivilegeValue(string host, string name, out long luid);
    [DllImport("advapi32.dll", SetLastError=true)]
    static extern bool AdjustTokenPrivileges(IntPtr token, bool all, ref Privilege p, int size, IntPtr prev, IntPtr count);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)]
    static extern uint GetFirmwareEnvironmentVariableEx(string name, string guid, [Out] byte[] data, uint length, out uint attrs);
    [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)]
    static extern bool SetFirmwareEnvironmentVariableEx(string name, string guid, byte[] data, uint length, uint attrs);

    public WindowsUefi() {
        IntPtr token;
        if (!OpenProcessToken(Process.GetCurrentProcess().Handle, 0x28, out token)) throw new Win32Exception();
        try {
            var p = new Privilege { Count=1, Attributes=2 };
            if (!LookupPrivilegeValue(null,"SeSystemEnvironmentPrivilege",out p.Luid) ||
                !AdjustTokenPrivileges(token,false,ref p,0,IntPtr.Zero,IntPtr.Zero) ||
                Marshal.GetLastWin32Error() != 0) throw new Win32Exception();
        } finally { CloseHandle(token); }
    }
    public byte[] Read(string name) { return ReadVariable(name,Global); }
    internal static void RequireSecureBoot(IUefi nv) {
        if(!(nv.Read("SecureBoot")??new byte[0]).SequenceEqual(new byte[]{1}) ||
           !(nv.Read("SetupMode")??new byte[0]).SequenceEqual(new byte[]{0}))
            throw new IOException("Could not confirm enforced Secure Boot in user mode.");
    }
    static byte[] ReadVariable(string name,string vendor) {
        byte[] data = new byte[65536];
        uint attrs;
        uint size = GetFirmwareEnvironmentVariableEx(name,vendor,data,(uint)data.Length,out attrs);
        if (size == 0) {
            if (Marshal.GetLastWin32Error() == 203) return null;
            throw new Win32Exception();
        }
        bool policy=name=="SecureBoot" || name=="SetupMode";
        if (policy ? attrs!=6 || size!=1 : name=="BootCurrent" ? attrs!=6 || size!=2 : attrs!=7)
            throw new InvalidDataException("Unexpected firmware variable attributes.");
        return data.Take((int)size).ToArray();
    }
    public void Write(string name, byte[] value) {
        if (!SetFirmwareEnvironmentVariableEx(name,Global,value,(uint)value.Length,7)) throw new Win32Exception();
    }
}

sealed class BootEntry {
    readonly IUefi nv;
    readonly byte[] entry;
    public BootEntry(IUefi nv, byte[] entry) { this.nv=nv; this.entry=entry; }
#if !NATIVE_ISO
    public static byte[] Encode(Guid esp, long start, long size, bool migration=false) {
        return EncodePath(esp,start,size,migration ? "Unsplit - Copy Mint" : "Unsplit",
            migration ? @"\EFI\Unsplit\migratex64.efi" : @"\EFI\Unsplit\unsplitx64.efi");
    }
#endif
    internal static byte[] EncodePath(Guid esp,long start,long size,string label,string file,uint number=1,long sector=512) {
        if (esp == Guid.Empty || start <= 0 || size <= 0 || number==0 || (sector!=512 && sector!=4096)
                || start%sector != 0 || size%sector != 0)
            throw new InvalidDataException("Invalid ESP.");
        var path=Encoding.Unicode.GetBytes(file+"\0");
        using (var bytes=new MemoryStream())
        using (var b=new BinaryWriter(bytes)) {
            b.Write(1u); b.Write((ushort)(42+4+path.Length+4));
            b.Write(Encoding.Unicode.GetBytes(label+"\0"));
            b.Write(new byte[]{4,1,42,0}); b.Write(number);
            b.Write(start/sector); b.Write(size/sector); b.Write(esp.ToByteArray());
            b.Write(new byte[]{2,2,4,4}); b.Write((ushort)(path.Length+4));
            b.Write(path); b.Write(new byte[]{127,255,4,0});
            return bytes.ToArray();
        }
    }
    static string Name(ushort id) { return "Boot"+id.ToString("X4"); }
    static byte[] Bytes(ushort[] ids) { return ids.SelectMany(x=>BitConverter.GetBytes(x)).ToArray(); }
    ushort[] Order() {
        byte[] order=nv.Read("BootOrder");
        if (order == null || order.Length<2 || order.Length%2!=0) throw new InvalidDataException("Invalid boot order.");
        return Enumerable.Range(0,order.Length/2).Select(i=>BitConverter.ToUInt16(order,i*2)).ToArray();
    }
    void Write(string name, byte[] expected, byte[] value) {
        if (!(nv.Read(name) ?? new byte[0]).SequenceEqual(expected))
            throw new IOException("Firmware changed during this operation. Review before retrying.");
        nv.Write(name,value);
        if (!(nv.Read(name) ?? new byte[0]).SequenceEqual(value))
            throw new IOException("Firmware readback failed. Boot Windows from the firmware menu.");
    }
    public ushort Allocate() {
        var order=Order();
        if (nv.Read("BootNext")!=null) throw new IOException("Another one-time boot is queued. Finish it first.");
        for (ushort id=0x100; id<0x200; id++)
            if (!order.Contains(id) && nv.Read(Name(id))==null) return id;
        throw new IOException("No unused firmware slot.");
    }
    void Ensure(ushort id) {
        var item=nv.Read(Name(id));
        if (item==null) {
            if (Order().Contains(id)) throw new IOException("Missing firmware entry is still referenced.");
            Write(Name(id),new byte[0],entry);
        } else if (!item.SequenceEqual(entry)) throw new IOException("Firmware slot belongs to another loader.");
    }
    public bool Registered(ushort id) { return Matches(id) && Order().Contains(id); }
    public bool Matches(ushort id) {
        return entry.SequenceEqual(nv.Read(Name(id)) ?? new byte[0]);
    }
    // A completed BootNext need not disappear from NVRAM. Reuse our own
    // unreferenced pilot entry only, preserving the full permanent boot order.
    public void ReplaceTransient(ushort id,BootEntry previous) {
        var current=nv.Read(Name(id));
        if (current==null || current.SequenceEqual(entry)) return;
        if (!current.SequenceEqual(previous.entry) || nv.Read("BootNext")!=null || Order().Contains(id))
            throw new IOException("Cannot replace a referenced or unrelated boot entry.");
        Write(Name(id),previous.entry,entry);
    }
    public void Queue(ushort id) {
        var next=nv.Read("BootNext");
        if (next!=null) {
            if (next.SequenceEqual(BitConverter.GetBytes(id)) && entry.SequenceEqual(nv.Read(Name(id)) ?? new byte[0])) return;
            throw new IOException("A different boot is already queued.");
        }
        Ensure(id);
        Write("BootNext",new byte[0],BitConverter.GetBytes(id));
    }
    public void CancelNext(ushort id) {
        var next=nv.Read("BootNext");
        if(next==null)return;
        if(!next.SequenceEqual(BitConverter.GetBytes(id)) || !Matches(id) || Order().Contains(id))
            throw new IOException("A different startup is pending. Nothing canceled.");
        Write("BootNext",next,new byte[0]);
    }
    // Used with a durable record of our transient slot. A different
    // selection belongs to somebody else and must survive rollback.
    internal void CancelOwnedNext(ushort id) {
        var next=nv.Read("BootNext");
        if(next!=null && next.SequenceEqual(BitConverter.GetBytes(id)))CancelNext(id);
    }
    public void Keep(ushort id) {
        if (nv.Read("BootNext")!=null) throw new IOException("Finish the queued boot first.");
        Ensure(id);
        var old=Order();
        var others=old.Where(x=>x!=id).ToArray();
        if (others.Length==0) throw new IOException("No fallback entry.");
        var updated=Bytes(new[]{id}.Concat(others).ToArray());
        if (!updated.SequenceEqual(Bytes(old))) Write("BootOrder",Bytes(old),updated);
    }
    public bool IsFirst(ushort id) {
        return Order()[0]==id && nv.Read("BootNext")==null &&
            entry.SequenceEqual(nv.Read(Name(id)) ?? new byte[0]);
    }
    public void CheckSlot(ushort id,bool installed,bool resuming) {
        var order=Order();
        var current=nv.Read(Name(id));
        bool present=current!=null;
        if (nv.Read("BootNext")!=null || order.Distinct().Count()!=order.Length ||
            (present && !entry.SequenceEqual(current)) || (!present && order.Contains(id)) ||
            (!resuming && (installed!=present || installed!=order.Contains(id))))
            throw new IOException("Check the Unsplit firmware entry and finish any one-time boot first.");
    }
    // BootCurrent is the firmware selection, so reaching Windows via GRUB is
    // deliberately insufficient. Allow Windows' optional BCD data after the path.
    ushort DirectWindows(Inventory.Part esp,uint number,long sector,out BootEntry windows) {
        var current=nv.Read("BootCurrent");
        const string hint="Restart and choose Windows Boot Manager directly in the firmware boot menu. Then reopen Unsplit.";
        if (current==null || current.Length!=2) throw new IOException(hint);
        ushort win=BitConverter.ToUInt16(current,0);
        var data=nv.Read(Name(win));
        const string file=@"\EFI\Microsoft\Boot\bootmgfw.efi";
        var expected=EncodePath(esp.Id,esp.Start,esp.Size,"Windows Boot Manager",file,number,sector);
        int start=expected.Length-6-2*file.Length;
        if (!Order().Contains(win) || data==null || data.Length<expected.Length ||
            !data.Take(start).SequenceEqual(expected.Take(start)) ||
            !String.Equals(Encoding.Unicode.GetString(data,start,file.Length*2),file,StringComparison.OrdinalIgnoreCase) ||
            !data.Skip(expected.Length-6).Take(6).SequenceEqual(expected.Skip(expected.Length-6)))
            throw new IOException(hint);
        windows=new BootEntry(nv,data);
        return win;
    }
    // The protected menu restarts to Windows after consuming BootNext.
    // Refuse a different default instead of reordering firmware entries.
    internal void RequireWindowsDefault(Inventory.Part esp,long sector) {
        BootEntry windows;
        ushort win=DirectWindows(esp,checked((uint)esp.Number),sector,out windows);
        if(!windows.IsFirst(win))throw new IOException("Windows Boot Manager must be the default before this switch.");
    }
    internal void QueueFromWindows(ushort id,Inventory.Part esp,long sector) {
        RequireWindowsDefault(esp,sector);
        var before=Order();
        if(before.Contains(id) || before.Distinct().Count()!=before.Length)
            throw new IOException("A Windows restart needs an unregistered, one-time entry.");
        Queue(id);
        if(!before.SequenceEqual(Order()) || !Matches(id))
            throw new IOException("Firmware settings changed. Check Windows Boot Manager.");
    }
    // Retiring a version must never edit BootOrder or clear any BootNext.
    internal void RetireTransient(ushort id,Inventory.Part esp,long sector) {
        RequireWindowsDefault(esp,sector);
        if(id<256 || id>=512 || !Matches(id) || Order().Contains(id) || nv.Read("BootNext")!=null)
            throw new IOException("Temporary entry is referenced or has changed.");
        Write(Name(id),entry,new byte[0]);
    }
    public void PreferDirectWindows(ushort id,Inventory.Part esp,bool resuming,long sector=512) {
        CheckSlot(id,true,resuming);
        BootEntry windows;
        ushort win=DirectWindows(esp,checked((uint)esp.Number),sector,out windows);
        if(win==id)throw new IOException("Check Windows Boot Manager.");
        if (!windows.IsFirst(win)) windows.Keep(win);
        if (!windows.IsFirst(win)) throw new IOException("Could not confirm Windows Boot Manager as the default.");
    }
    public void Remove(ushort id) {
        var old=Order();
        var next=nv.Read("BootNext");
        var data=nv.Read(Name(id));
        if (data==null && !old.Contains(id) && !(next??new byte[0]).SequenceEqual(BitConverter.GetBytes(id))) return;
        if (data==null || !entry.SequenceEqual(data)) throw new IOException("Unrecognized firmware entry. Nothing removed.");
        var others=old.Where(x=>x!=id).ToArray();
        if (others.Length==0) throw new IOException("Missing fallback. Keep Unsplit.");
        if (next!=null && next.SequenceEqual(BitConverter.GetBytes(id))) Write("BootNext",next,new byte[0]);
        if (others.Length!=old.Length) Write("BootOrder",Bytes(old),Bytes(others));
        Write(Name(id),entry,new byte[0]);
    }
}
