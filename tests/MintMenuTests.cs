using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

// Runs under Mono on disposable files and firmware only, with the real package resources.
static class MintMenuTests {
    sealed class Firmware : IUefi {
        readonly Dictionary<string,byte[]> data=new Dictionary<string,byte[]>();
        public byte[] Read(string key) { return data.ContainsKey(key)?data[key]:null; }
        public void Write(string key,byte[] value) {
            if(value.Length==0)data.Remove(key);
            else data[key]=value;
        }
    }
    static void Check(bool ok) { if(!ok)throw new Exception("Unexpected startup state."); }
    static void Reject(Action run) {
        try { run(); } catch(InvalidDataException) { return; } catch(IOException) { return; }
        throw new Exception("Unsafe transition accepted.");
    }
    static void Main() {
        var menu=new MintMenu();
        var nv=new Firmware();
        var part=new Inventory.Part { Number=1,Start=1<<20,Size=260<<20,Id=menu.Esp };
        byte[] order={0,0,0,1,3,0};
        nv.Write("BootOrder",order);
        nv.Write("BootCurrent",new byte[]{0,0});
        nv.Write("Boot0000",BootEntry.EncodePath(part.Id,part.Start,part.Size,"Windows Boot Manager",
            @"\EFI\Microsoft\Boot\bootmgfw.efi"));
        nv.Write("Boot0100",BootEntry.Encode(part.Id,part.Start,part.Size));
        string efi="esp",state=menu.State(efi),folder="test-image";
        Directory.CreateDirectory(folder);
        Directory.CreateDirectory(state);
        foreach(string name in new[]{"menu.env","last.env","closed.dat"})File.Copy(name,Path.Combine(state,name));
        string proof=Path.Combine(state,"closed.dat"),closed=Path.Combine(folder,"closed");
        File.WriteAllText(Path.Combine(folder,"complete"),menu.Token+"\n");
        File.WriteAllText(closed,"mint-checked incorrect\n");
        Reject(()=>menu.Receipt(folder,false));
        Reject(()=>menu.Stage(efi,0));
        menu.Stage(efi,menu.SpaceNeeded);
        menu.Queue(nv,part,512,efi);
        Check(nv.Read("BootNext").SequenceEqual(new byte[]{1,1}) && nv.Read("BootOrder").SequenceEqual(order));
        nv.Write("BootNext",new byte[0]);
        Action promote=()=>menu.Promote(nv,part,efi,folder);
        Reject(promote);
        // Reproduce a stop between GRUB and the initial read-write mount.
        var last=Path.Combine(state,"last.env");
        var witnessed=File.ReadAllBytes("witnessed");
        File.WriteAllBytes(closed,witnessed);
        File.WriteAllText(last,("# GRUB Environment Block\nus_last=waiting\n").PadRight(1024,'#'));
        var waiting=File.ReadAllBytes(last);
        var active=Path.Combine(folder,"active09");
        File.WriteAllText(active,"active");
        Reject(()=>menu.Rearm(efi,folder));
        File.Delete(active);
        File.WriteAllText(proof,"unverified");
        Reject(()=>menu.Rearm(efi,folder));
        Check(waiting.SequenceEqual(File.ReadAllBytes(last)));
        File.Copy("closed.dat",proof,true);
        menu.Rearm(efi,folder);
        Check(File.ReadAllBytes("last.env").SequenceEqual(File.ReadAllBytes(last)) &&
            witnessed.SequenceEqual(File.ReadAllBytes(closed)));
        Reject(promote);
        string prefix="mint-checked Mint-Menu-1 "+menu.Image+" "+menu.Build+" "+Guid.NewGuid().ToString("N")+" ";
        File.WriteAllText(closed,prefix+new string('0',64)+"\n");
        File.WriteAllText(proof,MigrationKit.Hash(File.ReadAllBytes(closed))+"\n");
        Reject(promote);
        try { menu.Receipt(folder,false); throw new Exception("Wrong parent accepted."); }
        catch(InvalidDataException e) { Check(!e.Message.Contains("'verify'")); }
        File.WriteAllText(closed,prefix+menu.Seed+"\n");
        try { menu.Receipt(folder,false); throw new Exception("Repeated trial accepted."); }
        catch(InvalidDataException e) { Check(e.Message.Contains("'verify'")); }
        Check(nv.Read("BootNext")==null && nv.Read("BootOrder").SequenceEqual(order));
        Reject(promote);
        File.WriteAllText(proof,MigrationKit.Hash(File.ReadAllBytes(closed))+"\n");
        foreach(var name in new[]{"active09","stop09-report","mint-request","restart.req","switch"}) {
            var file=Path.Combine(folder,name);
            File.WriteAllText(file,"present");
            Reject(promote);
            File.Delete(file);
        }
        File.WriteAllBytes(last,waiting);
        Reject(()=>menu.Rearm(efi,folder));
        File.Delete(last);
        Reject(promote);
        File.WriteAllText(last,"bad");
        Reject(promote);
        File.Copy("last.env",last,true);
        nv.Write("BootNext",new byte[]{3,0});
        Reject(promote);
        Check(nv.Read("BootOrder").SequenceEqual(order) && nv.Read("BootNext")[0]==3);
        nv.Write("BootNext",new byte[0]);
        promote();
        Check(nv.Read("BootOrder").SequenceEqual(new byte[]{1,1}.Concat(order)));
        menu.InspectReturn(efi,folder);
        string parent=MigrationKit.Hash(File.ReadAllBytes(closed));
        File.WriteAllText(closed,prefix+parent+"\n");
        Reject(()=>menu.InspectReturn(efi,folder));
        File.WriteAllText(proof,MigrationKit.Hash(File.ReadAllBytes(closed))+"\n");
        menu.InspectReturn(efi,folder);
        Reject(()=>menu.CheckReady(efi,folder,true));
        File.WriteAllBytes(last,waiting);
        Reject(()=>menu.InspectReturn(efi,folder));
        File.Copy("last.env",last,true);
        File.WriteAllText(Path.Combine(state,"menu.env"),
            "# GRUB Environment Block\nus_mode=fixed\nus_default=linux\nus_delay=-1\n".PadRight(1024,'#'));
        menu.InspectReturn(efi,folder);
        Check(nv.Read("BootOrder").SequenceEqual(new byte[]{1,1}.Concat(order)));
        nv.Write("BootCurrent",new byte[]{1,1});
        Reject(()=>menu.WindowsFirst(nv,part));
        nv.Write("BootCurrent",new byte[]{0,0});
        menu.WindowsFirst(nv,part);
        Check(nv.Read("BootOrder").SequenceEqual(order) && nv.Read("Boot0101")==null && nv.Read("Boot0100")!=null);
        Directory.CreateDirectory(Path.Combine(efi,"Unsplit"));
        string path=Path.Combine(efi,"Unsplit","mint-v19.efi"),saved=Path.Combine(folder,"mint-v19.efi");
        byte[] data=Encoding.ASCII.GetBytes("retired");
        string expected=MigrationKit.Hash(data);
        File.WriteAllBytes(path,data);
        Reject(()=>MintMenu.Archive(efi,folder,menu.Seed,true));
        MintMenu.Archive(efi,folder,expected,false);
        Check(File.Exists(path) && !File.Exists(saved));
        File.WriteAllText(saved,"other");
        Reject(()=>MintMenu.Archive(efi,folder,expected,true));
        Check(File.Exists(path) && File.ReadAllText(saved)=="other");
        File.Delete(saved);
        MintMenu.Archive(efi,folder,expected,true);
        Check(!File.Exists(path) && File.ReadAllBytes(saved).SequenceEqual(data));
        Console.WriteLine("PASS archive, refusal, one-time selection, activation and Windows rollback");
    }
}
