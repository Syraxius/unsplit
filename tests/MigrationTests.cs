// No WMI, power, physical drives, admin rights or firmware calls.
using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Collections.Generic;

sealed class MigrationTests : IUefi {
    readonly Dictionary<string,byte[]> vars=new Dictionary<string,byte[]>();
    bool fail;
    public byte[] Read(string key) { return vars.ContainsKey(key) ? vars[key] : null; }
    public void Write(string key,byte[] value) {
        if (fail) { fail=false; return; }
        if (value.Length==0) vars.Remove(key); else vars[key]=value;
    }
    static void Assert(bool value) { if (!value) throw new Exception("Unexpected migration result"); }
    static void Reject(Action action) {
        try { action(); }
        catch (InvalidDataException) { return; }
        catch (IOException) { return; }
        throw new Exception("Unsafe operation accepted");
    }
    void Boot() {
        var guid=Guid.NewGuid();
        byte[] data=BootEntry.Encode(guid,1048576,268435456);
        Assert(BitConverter.ToUInt32(data,0)==1 && BitConverter.ToUInt16(data,4)==data.Length-22);
        Assert(BitConverter.ToUInt64(data,30)==2048 && BitConverter.ToUInt64(data,38)==524288);
        Assert(data.Skip(46).Take(16).SequenceEqual(guid.ToByteArray()));
        Assert(Encoding.Unicode.GetString(data,68,data.Length-72)=="\\EFI\\Unsplit\\unsplitx64.efi\0");
        var entry=new BootEntry(this,data);
        byte[] original={3,0,1,0};
        Write("BootOrder",original);
        Write("Boot0100",new byte[]{55});
        ushort id=entry.Allocate();
        Assert(id==257);
        fail=true;
        Reject(()=>entry.Queue(id));
        Assert(Read("BootNext")==null);
        entry.Queue(id);
        entry.Queue(id);
        Assert(Read("BootOrder").SequenceEqual(original) && Read("BootNext").SequenceEqual(BitConverter.GetBytes(id)));
        Reject(()=>entry.Keep(id));
        entry.Remove(id);
        Assert(Read("BootNext")==null && Read("Boot0101")==null);
        var launch=new BootEntry(this,BootEntry.Encode(guid,1048576,268435456,true));
        launch.Queue(id);
        Assert(launch.Matches(id) && !entry.Matches(id));
        Reject(()=>entry.ReplaceTransient(id,launch));
        vars.Remove("BootNext");
        entry.ReplaceTransient(id,launch);
        Assert(entry.Matches(id) && Read("BootOrder").SequenceEqual(original));
        launch.ReplaceTransient(id,entry);
        launch.Remove(id);
        Write("BootNext",new byte[]{3,0});
        Reject(()=>entry.Allocate());
        Reject(()=>entry.Queue(id));
        vars.Remove("BootNext");
        entry.Queue(id); vars.Remove("BootNext");
        entry.Keep(id); entry.Keep(id);
        Reject(()=>launch.ReplaceTransient(id,entry));
        Assert(Read("BootOrder").SequenceEqual(new byte[]{1,1,3,0,1,0}));
        Write("Boot0101",new byte[]{77});
        Reject(()=>entry.Remove(id));
        Write("Boot0101",data);
        Write("BootOrder",new byte[]{1,1,3,0,1,0,9,0});
        entry.Remove(id); entry.Remove(id);
        Assert(Read("BootOrder").SequenceEqual(new byte[]{3,0,1,0,9,0}) && Read("Boot0100")[0]==55);
    }
    void Management(MigrationKit kit,string root) {
        var g=LinuxUsage.GiB;
        Assert(MigrationKit.Ceiling(924*g)==882*g && MigrationKit.ValidSize(882*g,924*g));
        Assert(!MigrationKit.ValidSize(883*g,924*g) && !MigrationKit.ValidSize(128*g+1,924*g));
        ManagedMint.CheckSingle(kit,new[]{kit.Token},new[]{kit.Folder});
        Reject(()=>ManagedMint.CheckSingle(kit,new[]{kit.Token,"foreign"},new[]{kit.Folder}));
        Reject(()=>ManagedMint.CheckSingle(kit,new[]{kit.Token},new[]{kit.Folder,"foreign"}));
        string dir=Directory.CreateDirectory(Path.Combine(root,"manage")).FullName;
        var esp=new Inventory.Part{Number=1,Id=Guid.NewGuid(),Start=1048576,Size=268435456};
        var boot=new BootEntry(this,BootEntry.Encode(esp.Id,esp.Start,esp.Size));
        Write("BootOrder",new byte[]{3,0,0,0});
        var win=BootEntry.EncodePath(esp.Id,esp.Start,esp.Size,"Windows Boot Manager",@"\EFI\MICROSOFT\BOOT\BOOTMGFW.EFI");
        Write("Boot0000",win.Concat(new byte[]{96,45}).ToArray());
        boot.Keep(256);
        var old=new byte[]{77};
        var oldMenu=new byte[]{88};
        var legacy=new[]{MigrationKit.Hash(old),MigrationKit.Hash(oldMenu),"mint-v18.efi"};
        var original=Path.Combine(dir,"mint-09d.efi");
        var kernel=Path.Combine(dir,MigrationKit.Names[0]);
        var menu=Path.Combine(dir,MigrationKit.Names[1]);
        var prefs=Path.Combine(dir,MigrationKit.Names[2]);
        File.WriteAllBytes(menu,oldMenu); File.WriteAllBytes(prefs,new byte[]{31});
        File.WriteAllBytes(original,new byte[]{0});
        Action<string,string> swap=(s,d)=>File.Replace(s,d,null);
        Reject(()=>MigrationRunner.CapacityFiles(kit,legacy,dir,root,true,swap));
        File.WriteAllBytes(original,old);
        MigrationRunner.CapacityFiles(kit,legacy,dir,root,false,swap);
        Assert(!File.Exists(kernel));
        Reject(()=>MigrationRunner.CapacityFiles(kit,legacy,dir,root,true,(s,d)=>{throw new IOException();}));
        Assert(File.Exists(original) && File.ReadAllBytes(menu).SequenceEqual(oldMenu));
        MigrationRunner.CapacityFiles(kit,legacy,dir,root,true,swap);
        MigrationRunner.CapacityFiles(kit,legacy,dir,root,true,swap);
        Assert(!File.Exists(original) && File.Exists(kernel) && File.ReadAllBytes(prefs)[0]==31);
        // An already expanded image needs a new loader without touching the original backup.
        string shared=Path.Combine(dir,"mint-v18.efi");
        File.Move(kernel,shared);
        File.WriteAllBytes(menu,oldMenu);
        Reject(()=>MigrationRunner.CapacityFiles(kit,legacy,dir,root,true,swap,true));
        File.WriteAllBytes(shared,old);
        MigrationRunner.CapacityFiles(kit,legacy,dir,root,false,swap,true);
        Assert(!File.Exists(kernel));
        Reject(()=>MigrationRunner.CapacityFiles(kit,legacy,dir,root,true,(s,d)=>{throw new IOException();},true));
        Assert(File.Exists(shared) && File.ReadAllBytes(menu).SequenceEqual(oldMenu));
        MigrationRunner.CapacityFiles(kit,legacy,dir,root,true,swap,true);
        MigrationRunner.CapacityFiles(kit,legacy,dir,root,true,swap,true);
        Assert(!File.Exists(shared) && File.Exists(kernel) && File.ReadAllBytes(prefs)[0]==31);
        Assert(File.Exists(Path.Combine(root,"previous-boot","mint-09d.efi")) &&
            File.Exists(Path.Combine(root,"previous-mint-v18.efi","mint-v18.efi")));
        var state=new ManagedMint();
        int deleted=0;
        string saved=state.Record;
        Action<ManageAction,string> act=(a,t)=>state=state.Change(kit,a,t,dir,"seed",boot,256,esp,
            v=>saved=v,()=>{},()=>{ Assert(!File.Exists(kernel)); deleted++; });
        Reject(()=>act(ManageAction.Detach,""));
        Reject(()=>act(ManageAction.Delete,ManagedMint.Name+" "));
        Reject(()=>act(ManageAction.Delete,ManagedMint.Name.ToLowerInvariant()));
        Reject(()=>act(ManageAction.RemoveMenu,null));
        Write("BootCurrent",new byte[]{0,1});
        Reject(()=>act(ManageAction.RemoveMenu,null));
        Write("BootCurrent",new byte[]{0,0});
        Read("Boot0000")[55]^=1;
        Reject(()=>act(ManageAction.RemoveMenu,null));
        Read("Boot0000")[55]^=1;
        File.WriteAllText(Path.Combine(dir,"unknown"),"other");
        Reject(()=>act(ManageAction.RemoveMenu,null));
        File.Delete(Path.Combine(dir,"unknown"));
        Assert(state.Normal && saved==state.Record && deleted==0 && boot.IsFirst(256));
        act(ManageAction.RemoveMenu,null);
        Assert(!File.Exists(kernel) && !File.Exists(menu) && deleted==0 && state.Image=="Attached" &&
            Read("BootOrder").SequenceEqual(new byte[]{0,0,3,0}));
        act(ManageAction.RestoreMenu,null);
        Assert(state.Normal && File.Exists(kernel) && boot.IsFirst(256));
        act(ManageAction.Detach,ManagedMint.Name);
        Assert(!File.Exists(kernel) && File.Exists(menu) && state.Image=="Detached" && deleted==0);
        act(ManageAction.RemoveMenu,null);
        act(ManageAction.RestoreMenu,null);
        Assert(!File.Exists(kernel) && File.Exists(menu));
        act(ManageAction.Reattach,null);
        Assert(File.Exists(kernel) && deleted==0 && state.Normal);
        Reject(()=>state.Change(kit,ManageAction.Delete,ManagedMint.Name,dir,"seed",boot,256,esp,
            v=>saved=v,()=>{},()=>{throw new IOException();}));
        state=new ManagedMint(saved);
        Assert(state.Pending=="Delete");
        Reject(()=>act(ManageAction.RemoveMenu,null));
        Reject(()=>act(ManageAction.Delete,""));
        act(ManageAction.Delete,ManagedMint.Name);
        Assert(deleted==1 && state.Image=="Deleted" && state.Menu && File.ReadAllBytes(prefs)[0]==31);
        Reject(()=>act(ManageAction.Delete,ManagedMint.Name));
        Console.WriteLine("PASS capacity upgrade, interruptions, paired detach, reattach, boot removal and restoration");
    }
    static void Files(string root) {
        var esp=Guid.NewGuid();
        var volume=@"\\?\Volume"+Guid.NewGuid().ToString("B")+@"\";
        var paths=new[]{volume.ToUpperInvariant()};
        var type=new Guid(Inventory.Esp);
        Assert(Inventory.MatchesEfiVolume(volume,paths,true,type,esp,esp));
        Assert(!Inventory.MatchesEfiVolume(volume,paths,false,type,esp,esp));
        Assert(!Inventory.MatchesEfiVolume(volume,paths,true,type,esp,Guid.NewGuid()));
        Assert(!Inventory.MatchesEfiVolume(volume,paths,true,new Guid(Inventory.Data),esp,esp));
        Assert(!Inventory.MatchesEfiVolume(volume,new[]{@"Z:\"},true,type,esp,esp));
        Assert(!Inventory.MatchesEfiVolume(@"Z:\",new[]{@"Z:\"},true,type,esp,esp));
        var pc=Inventory.Sample();
        pc.Example=false; pc.Admin=true; pc.Healthy=pc.Windows11=pc.SupportedDisk=true;
        pc.Sector=512; pc.DiskId=Guid.NewGuid(); pc.OS=2;
        pc.Volume="C:"; pc.FileSystem="NTFS"; pc.Encryption="Decrypted"; pc.SecureBoot="Off";
        pc.Parts.Clear();
        for(int i=0;i<7;i++) pc.Parts.Add(new Inventory.Part{Number=i+1, Id=Guid.NewGuid(), Start=i*1024,Size=1024,
            SystemPartition=i==0,Type=i==0?Inventory.Esp:i==4?Inventory.Linux:Inventory.Data,Usage=new LinuxUsage{Used=123}});
        var parts=new[]{new byte[]{12},new byte[]{34},new byte[]{56},new byte[]{88}};
        var token=new string('f',64);
        var text="paired-v2\n"+MigrationKit.Fingerprint(pc)+"\n"+token+"\n"+Guid.NewGuid()+"\n"+
            String.Join("\n",parts.Select(MigrationKit.Hash));
        var kit=new MigrationKit(text,parts);
        new MigrationTests().Management(kit,root);
        Reject(()=>new MigrationKit(text.Replace("paired-v2","paired-v1"),parts));
        Reject(()=>new MigrationKit(text.Replace("paired-v2","fixture"),parts));
        kit.Check(pc,false);
        pc.Example=true; Reject(()=>kit.Check(pc,false)); pc.Example=false;
        pc.Parts[6].Size++; Reject(()=>kit.Check(pc,true)); pc.Parts[6].Size--;
        pc.SecureBoot="On"; Reject(()=>kit.Check(pc,false)); pc.SecureBoot="Off";
        pc.Encryption="Unknown"; Reject(()=>kit.Check(pc,false)); pc.Encryption="Decrypted";
        var dir=Path.Combine(root,"efi");
        kit.Files(dir,true,MigrationAction.Stage,true);
        Assert(File.Exists(Path.Combine(dir,"migratex64.efi")) && !File.Exists(Path.Combine(dir,"unsplitx64.efi")));
        kit.Files(dir,false,MigrationAction.Retry);
        kit.RetireLauncher(dir);
        Assert(!File.Exists(Path.Combine(dir,"migratex64.efi")));
        Reject(()=>kit.Files(dir,true,MigrationAction.Stage));
        kit.Files(dir,false,MigrationAction.Accept);
        // A post-reclaim update retains user preferences and must refuse
        // unknown files, even if their lengths match the known menu.
        var menu=Path.Combine(dir,"unsplitx64.efi");
        var prefs=Path.Combine(dir,"settings.env");
        var seed=new byte[]{22};
        string prior=MigrationKit.Hash(seed);
        Action<string,string> swap=(src,dst)=>File.Replace(src,dst,null);
        File.WriteAllBytes(prefs,new byte[]{23});
        File.WriteAllBytes(menu,seed);
        Reject(()=>kit.RefreshMenu(dir,"unknown",true,swap));
        Assert(kit.RefreshMenu(dir,prior,false,swap));
        Assert(Directory.GetFiles(dir).Length==3);
        Reject(()=>kit.RefreshMenu(dir,prior,true,(s,d)=>{throw new IOException("simulated failure");}));
        Assert(File.ReadAllBytes(menu).SequenceEqual(seed));
        string saved=Path.Combine(dir,"menu-"+prior+".bak");
        Assert(File.ReadAllBytes(saved).SequenceEqual(seed));
        File.WriteAllBytes(saved,new byte[]{90});
        Reject(()=>kit.RefreshMenu(dir,prior,true,swap));
        File.WriteAllBytes(saved,seed);
        Assert(kit.RefreshMenu(dir,prior,true,swap));
        Assert(!kit.RefreshMenu(dir,prior,true,swap));
        Assert(File.ReadAllBytes(menu).SequenceEqual(parts[1]) && File.ReadAllBytes(prefs)[0]==23);
        Assert(File.ReadAllBytes(saved).SequenceEqual(seed));
        File.Delete(saved);
        File.WriteAllBytes(prefs,parts[2]);
        File.WriteAllBytes(Path.Combine(dir,"unsplitx64.efi"),new byte[]{99});
        Reject(()=>kit.Files(dir,false,MigrationAction.Rollback));
        Assert(File.Exists(Path.Combine(dir,"mint-v19.efi")));
        File.WriteAllBytes(Path.Combine(dir,"unsplitx64.efi"),parts[1]);
        File.WriteAllText(Path.Combine(dir,"other"),"preserve");
        kit.Files(dir,false,MigrationAction.Rollback);
        Assert(Directory.GetFiles(dir).Length==1 && File.Exists(Path.Combine(dir,"other")));
        var folder=Path.Combine(root,"image");
        Assert(kit.Inspect(folder)==CopyState.Absent);
        Directory.CreateDirectory(folder);
        Assert(kit.Inspect(folder)==CopyState.Partial);
        File.WriteAllText(Path.Combine(folder,"active09"),"");
        Assert(kit.Inspect(folder)==CopyState.Unclosed);
        string arm=folder+".arm";
        MigrationKit.Create(arm,Encoding.ASCII.GetBytes(token+" 1700000000"));
        Reject(()=>MigrationKit.Create(arm,new byte[1]));
        kit.CancelArm(arm);
        File.WriteAllText(arm,"other");
        Reject(()=>kit.CancelArm(arm));
        Assert(File.Exists(arm));
    }
    static void Fixture(string[] args) {
        var fields=File.ReadAllLines("payload/pair.txt");
        Assert(fields[0]=="fixture");
        fields[0]="paired-v2";
        var kit=new MigrationKit(String.Join("\n",fields),
            MigrationKit.Names.Select(n=>File.ReadAllBytes(Path.Combine("payload",n=="mint-v19.efi" ? "mint-09d.efi" : n))).ToArray());
        if (args[0]=="stage") {
            kit.Files("staged",true,MigrationAction.Stage,true);
            Assert(!File.Exists("staged/unsplitx64.efi"));
            kit.Arm("arm",long.Parse(args[1]));
        } else if (args[0]=="returned") {
            Assert(kit.Inspect("receipts",384*1024*1024)==CopyState.Returned);
            kit.Files("staged",false,MigrationAction.Retry);
            kit.RetireLauncher("staged");
            Assert(!File.Exists("staged/migratex64.efi"));
            Console.WriteLine("PASS Windows reader accepted the VM image and clean shutdown");
        } else throw new InvalidDataException();
    }
    public static void Main(string[] args) {
        if (args.Length>0) { Fixture(args); return; }
        new MigrationTests().Boot();
        string root=Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        try { Files(root); } finally { Directory.Delete(root,true); }
        Console.WriteLine("PASS firmware sequencing, rollback, pairing, receipt and file refusal cases");
    }
}
