using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;

static class MintSlotTests {
    sealed class Firmware : IUefi {
        internal Dictionary<string,byte[]> Vars=new Dictionary<string,byte[]>();
        public byte[] Read(string key) { return Vars.ContainsKey(key)?Vars[key]:null; }
        public void Write(string key,byte[] value) {
            if(value.Length==0)Vars.Remove(key);
            else Vars[key]=value;
        }
    }
    static void Check(bool ok) { if(!ok)throw new Exception("Unexpected slot state."); }
    static void Refuse(Action action) {
        try { action(); } catch(InvalidDataException) { return; } catch(IOException) { return; }
        throw new Exception("Unexpected acceptance.");
    }
    [STAThread]
    static void Main(string[] args) {
        if(args.Length==0) { Cases();return; }
        if(args.Length==1 && args[0]=="consent") { ConsentCases();return; }
        if(args.Length==3 && args[0]=="preview") {
            var preview=new MintPreview(File.ReadAllText("preview"),File.ReadAllText("token"),
                File.ReadAllText("layout"),File.ReadAllBytes("shim.efi"),File.ReadAllBytes("menu.efi"),
                File.ReadAllBytes("direct.efi"),File.ReadAllBytes("manager.efi"));
            var part=new Inventory.Part { Number=1,Id=preview.Esp,Start=long.Parse(args[1]),Size=long.Parse(args[2]) };
            var firmware=new Firmware();
            firmware.Vars["BootOrder"]=new byte[]{1,0};
            firmware.Vars["BootCurrent"]=new byte[]{1,0};
            firmware.Vars["Boot0001"]=BootEntry.EncodePath(part.Id,part.Start,part.Size,"Windows Boot Manager",
                @"\EFI\Microsoft\Boot\bootmgfw.efi");
            firmware.Vars["SecureBoot"]=new byte[]{1};
            firmware.Vars["SetupMode"]=new byte[]{0};
            preview.Prepare(firmware,part,run=>run("efi"),dir=>part.Size,()=>{});
            Check(firmware.Vars["BootOrder"].SequenceEqual(new byte[]{1,0}));
            foreach(var key in new[]{"Boot0100","BootNext"})
                Console.WriteLine(key+" "+BitConverter.ToString(firmware.Read(key)).Replace("-",""));
            return;
        }
        if(args.Length!=6)throw new ArgumentException();
        Func<string,MintSlot> load=dir=>new MintSlot(File.ReadAllText(Path.Combine(dir,"pair")),
            File.ReadAllBytes(Path.Combine(dir,"shim.efi")),File.ReadAllBytes(Path.Combine(dir,"menu.efi")),
            File.ReadAllBytes(Path.Combine(dir,"direct.efi")),File.ReadAllBytes(Path.Combine(dir,"manager.efi")));
        var slot=load(".");
        var other=args[3]=="-"?null:load(args[3]);
        string folder=args[4],serial=args[5]=="-"?null:File.ReadAllText(args[5]);
        string ticket=Path.Combine(folder,"ticket");
        Func<string> read=()=>System.Text.RegularExpressions.Regex.Match(serial,
            @"Save this shutdown code for Windows +([0-9a-f]{16})").Groups[1].Value;
        if(args[2]=="review") {
            slot.Review(folder,serial);
            if(other==null)Check(MintSession.ReturnCode(slot,folder,ticket,read)!=null);
            return;
        }
        var esp=new Inventory.Part{Number=1,Id=slot.Esp,Start=long.Parse(args[0]),Size=long.Parse(args[1])};
        var nv=new Firmware();
        nv.Vars["BootOrder"]=new byte[]{1,0};
        nv.Vars["BootCurrent"]=new byte[]{1,0};
        nv.Vars["Boot0001"]=BootEntry.EncodePath(slot.Esp,esp.Start,esp.Size,"Windows Boot Manager",
            @"\EFI\Microsoft\Boot\bootmgfw.efi");
        ushort number=ushort.Parse(args[2]);
        var entry=slot.Entry(nv,esp,512);
        if(other==null) {
            if(serial!=null)slot.Review(folder,serial);
            string code=MintSession.ReturnCode(slot,folder,ticket,read);
            MintSession.Prepare(folder,ticket,slot,"stop09-fixture.txt",code,()=>entry.QueueFromWindows(number,esp,512));
        } else slot.Arm(folder,serial,other,()=>entry.QueueFromWindows(number,esp,512));
        Check(nv.Read("BootOrder").SequenceEqual(new byte[]{1,0}));
        foreach(var name in new[]{"Boot"+number.ToString("X4"),"BootNext"})
            Console.WriteLine(name+" "+BitConverter.ToString(nv.Read(name)).Replace("-",""));
    }
    static void ConsentCases() {
        var id=Guid.NewGuid();
        byte[] linux={1};
        string text="Mint-Recovery-1:"+id.ToString("N")+"\n"+Guid.NewGuid()+"\n"+Guid.NewGuid()+"\n"+
            Guid.NewGuid()+"\n"+new string('a',64)+"\n7.0.0-44-generic\n"+Guid.NewGuid().ToString("N")+
            "\n"+MigrationKit.Hash(linux).Substring(0,32)+"\n";
        var slot=new MintSlot(text,new byte[]{1},new byte[]{2},linux,new byte[]{4});
        foreach(bool install in new[]{true,false})using(var form=MintSession.RecoveryConsent(slot,install)) {
            var boxes=form.Controls.OfType<CheckBox>().ToArray();
            var button=form.Controls.OfType<Button>().Single(b=>b.DialogResult==DialogResult.OK);
            var labels=form.Controls.OfType<Panel>().SelectMany(p=>p.Controls.OfType<Label>()).ToArray();
            Check(labels.Any(l=>l.Text=="Experimental") && labels.Any(l=>l.Text==id.ToString("D").ToUpperInvariant()));
            Check(!form.Controls.OfType<TextBox>().Any() && form.AcceptButton==null && form.CancelButton!=null);
            Check(boxes.Length==2 && boxes.All(b=>!b.Checked) && !button.Enabled);
            Check(button.Text==(install?"Stage boot files":"Boot Mint once"));
            Check(form.ClientSize.Height<=690 && boxes.All(b=>b.Bottom<button.Top &&
                TextRenderer.MeasureText(b.Text,b.Font).Width+26<=b.Width));
            boxes[1].Checked=true;Check(!button.Enabled);
            boxes[0].Checked=true;Check(button.Enabled);
            boxes[1].Checked=false;Check(!button.Enabled);
        }
        Console.WriteLine("PASS experimental consent starts off and requires backup and risk confirmation");
    }
    static void BitLockerCases(string root,string common,MintSlot plain) {
        byte[] linux={6,7};
        string build=Guid.NewGuid().ToString("N");
        string text=common.Replace("Mint-2\n","Mint-BitLocker-1\n")+"7.0.0-44-generic\n"+build+
            "\n"+MigrationKit.Hash(linux).Substring(0,32)+"\n";
        Func<MintSlot> load=()=>new MintSlot(text,new byte[]{1},new byte[]{2},linux,new byte[]{4});
        var locked=load();
        Check(locked.BitLocker && !plain.BitLocker && locked.Folder=="Unsplit-"+build);
        Refuse(()=>locked.Pair(plain));
        Refuse(()=>plain.Pair(locked));
        Refuse(()=>new MintSlot(text,new byte[]{1},new byte[]{2},new byte[]{8},new byte[]{4}));
        var pc=new Inventory { SecureBoot="On", Encryption="Decrypted" };
        Check(plain.AcceptsHost(pc) && !locked.AcceptsHost(pc));
        foreach(long sku in new long[]{98,99,100,101}) {
            pc.WindowsSku=sku;
            Check(MintSession.HomeWarning(locked,pc)!=null && MintSession.HomeWarning(plain,pc)==null);
        }
        foreach(long sku in new long[]{0,4,48,97,102}) {
            pc.WindowsSku=sku;
            Check(MintSession.HomeWarning(locked,pc)==null && !locked.AcceptsHost(pc));
        }
        pc.WindowsSku=101;
        StageCases(root,plain,locked,pc);
        pc.Encryption="BitLocker protected";
        pc.HasExternalKey=true;
        Check(!plain.AcceptsHost(pc) && !locked.AcceptsHost(pc));
        pc.HasRecoveryPassword=true;
        pc.HasTpmProtector=true;
        pc.UsesXts=true;
        Check(locked.AcceptsHost(pc));
        Check(MintSession.HomeWarning(locked,pc)==null);
        pc.HasExternalKey=false;
        Check(!locked.AcceptsHost(pc) && MintSession.HomeWarning(locked,pc)!=null);
        Guid key=Guid.NewGuid();
        string recovery=text.Replace("Mint-BitLocker-1","Mint-Recovery-1:"+key.ToString("N"));
        Func<string,MintSlot> parse=meta=>new MintSlot(meta,new byte[]{1},new byte[]{2},linux,new byte[]{4});
        var paired=parse(recovery);
        Check(paired.RecoveryId==key && paired.BitLocker && paired.Folder==locked.Folder);
        Check(!paired.AcceptsHost(pc) && MintSession.HomeWarning(paired,pc)==null);
        pc.RecoveryIds=new[]{key};
        Check(MintSession.FirstBootHelp(plain)==null && MintSession.FirstBootHelp(locked).Contains("USB") &&
            !MintSession.FirstBootHelp(paired).Contains("USB") && MintSession.FirstBootHelp(paired).Contains("48"));
        Refuse(()=>MintSession.RecoveryConsent(locked,true));
        Check(!paired.AcceptsHost(pc) && paired.RecoveryProblem(pc).Contains("TPM 2.0"));
        Check(!Inventory.EnabledTpm2(null,true,true) && !Inventory.EnabledTpm2("1.2",true,true) &&
            !Inventory.EnabledTpm2("2.0",true,null) && !Inventory.EnabledTpm2("2.0",false,true) &&
            !Inventory.EnabledTpm2("2.0","true",true) && Inventory.EnabledTpm2("2.0, 0, 1.59",true,true));
        pc.ActiveTpm2=true;
        foreach(int edition in new[]{98,99,100,101}) {
            pc.WindowsSku=edition;
            Check(paired.AcceptsHost(pc));
            pc.RecoveryIds=new[]{key,Guid.NewGuid()};
            Check(!paired.AcceptsHost(pc) && paired.RecoveryProblem(pc).Contains("Multiple"));
            pc.WindowsSku=129;Check(paired.AcceptsHost(pc));
            pc.RecoveryIds=new[]{key};
        }
        pc.WindowsSku=0;Check(!paired.AcceptsHost(pc));pc.WindowsSku=101;
        Check(paired.AcceptsHost(pc) && !locked.AcceptsHost(pc));
        pc.HasTpmProtector=false;Check(!paired.AcceptsHost(pc));pc.HasTpmProtector=true;
        pc.UsesXts=false;Check(!paired.AcceptsHost(pc));pc.UsesXts=true;
        pc.SecureBoot="Off";Check(!paired.AcceptsHost(pc));pc.SecureBoot="On";
        pc.Encryption="Encrypted or changing";Check(!paired.AcceptsHost(pc));pc.Encryption="BitLocker protected";
        pc.RecoveryIds=new[]{Guid.NewGuid()};
        Check(!paired.AcceptsHost(pc));
        foreach(string bad in new[]{"",new string('0',32),new string('5',48),"xyz",key.ToString("D")})
            Refuse(()=>parse(recovery.Replace(key.ToString("N"),bad)));
        Refuse(()=>paired.Pair(plain));
        Console.WriteLine("PASS recovery ID binding, TPM, Secure Boot, rotation and USB separation");
        pc.HasExternalKey=true;
        Check(!paired.AcceptsHost(pc));
        Console.WriteLine("PASS Windows Home protected setup warning, plaintext and existing protectors");
        pc.HasTpmProtector=false; Check(!locked.AcceptsHost(pc)); pc.HasTpmProtector=true;
        pc.HasRecoveryPassword=false; Check(!locked.AcceptsHost(pc)); pc.HasRecoveryPassword=true;
        pc.UsesXts=false; Check(!locked.AcceptsHost(pc)); pc.UsesXts=true;
        pc.SecureBoot="Off";
        Check(!locked.AcceptsHost(pc) && MintSession.HomeWarning(locked,pc)==null);
        pc.SecureBoot="On";
        pc.Encryption="Encrypted or changing"; Check(!locked.AcceptsHost(pc));
        pc.HasExternalKey=false;
        Check(MintSession.HomeWarning(locked,pc)==null);
        string state=Directory.CreateDirectory(Path.Combine(root,"checked")).FullName;
        string seal=Path.Combine(root,locked.Folder,"startup.cred");
        locked.Stage(root,100L<<20);
        locked.CheckSeal(root,state,false,false);
        Refuse(()=>locked.CheckSeal(root,state,true,true));
        File.WriteAllText(seal+".new","incomplete");
        Refuse(()=>locked.Verify(root));
        File.Delete(seal+".new");
        File.WriteAllBytes(seal,new byte[131073]);
        Refuse(()=>load().CheckSeal(root,state,true,true));
        File.WriteAllText(seal,"synthetic");
        Refuse(()=>load().CheckSeal(root,state,false,false));
        locked.CheckSeal(root,state,true,false);
        Check(!File.Exists(Path.Combine(state,"startup.sha256")));
        locked.CheckSeal(root,state,true,true);
        load().CheckSeal(root,state,true,false);
        File.WriteAllText(seal,"changed");
        Refuse(()=>load().CheckSeal(root,state,true,true));
        File.Delete(seal);
        Refuse(()=>load().CheckSeal(root,state,true,true));
        Directory.Delete(Path.Combine(root,locked.Folder),true);
        Directory.Delete(state,true);
    }
    static void StageCases(string root,MintSlot previous,MintSlot target,Inventory pc) {
        string folder=Directory.CreateDirectory(Path.Combine(root,"stage-image")).FullName;
        string before=Directory.CreateDirectory(Path.Combine(root,"stage-previous")).FullName;
        string after=Path.Combine(root,"stage-new");
        string ticket=Path.Combine(before,"last-request"),closed=Path.Combine(folder,"closed");
        string report="stop09-"+Guid.NewGuid()+".txt",legacy=previous.Image+"\n";
        string prior=previous.Request(legacy),last=previous.Request("mint-checked "+prior);
        string receipt="mint-checked "+last,digest=MigrationKit.Hash(Encoding.ASCII.GetBytes(receipt));
        string pin=previous.Build+":"+digest;
        File.WriteAllText(Path.Combine(folder,"complete"),previous.Token+"\n");
        File.WriteAllText(Path.Combine(folder,"reviewed-"+report),"unmount child filesystem (exit 32)\n");
        File.WriteAllText(ticket+".legacy",legacy);
        File.WriteAllText(ticket+".prior",prior);
        File.WriteAllText(ticket,last);
        File.WriteAllText(closed,receipt);
        Func<string,string> lookup=build=>{ Check(build==previous.Build); return before; };
        Action check=()=>MintSession.CheckSource(target,pc,pin,folder,report,after,lookup);
        check();
        Check(!Directory.Exists(after));
        Refuse(()=>MintSession.CheckSource(previous,pc,pin,folder,report,after,lookup));
        foreach(string bad in new[]{null,"",previous.Build+":"+new string('a',64),target.Build+":"+digest,
                                     "../"+pin,pin+"\n",new string('0',32)+":"+digest})
            Refuse(()=>MintSession.CheckSource(target,pc,bad,folder,report,after,lookup));
        pc.Encryption="BitLocker protected";
        Refuse(check);
        pc.Encryption="Decrypted";
        Directory.CreateDirectory(after);
        foreach(string path in new[]{ticket+".returned",Path.Combine(folder,"active09"),
                    Path.Combine(folder,"mint-request"),Path.Combine(folder,"stop09-new"),
                    Path.Combine(after,"startup.sha256"),Path.Combine(after,"last-request")}) {
            File.WriteAllText(path,"");
            Refuse(check);
            File.Delete(path);
        }
        foreach(string path in new[]{ticket,ticket+".legacy",ticket+".prior",closed}) {
            string saved=File.ReadAllText(path);
            File.WriteAllText(path,"other");
            Refuse(check);
            File.WriteAllText(path,saved);
        }
        check();
        Refuse(()=>MintSession.ReturnCode(target,folder,Path.Combine(after,"last-request"),()=>null));
        Refuse(()=>MintSession.Rescan(folder,ticket,target,report,digest,()=>true,()=>{},null));
        string code=MigrationKit.Hash(Encoding.ASCII.GetBytes(last)).Substring(0,16);
        Check(MintSession.ReturnCode(previous,folder,ticket,()=>code)==code);
        Check(MigrationKit.Matches(closed,receipt) && !Directory.EnumerateFileSystemEntries(after).Any());
        Console.WriteLine("PASS protected staging preserves the current session and refuses cross-build authorization");
    }
    static void Cases() {
        var common="Mint-2\n"+Guid.NewGuid()+"\n"+Guid.NewGuid()+"\n"+Guid.NewGuid()+"\n"+new string('a',64)+"\n";
        Func<byte,MintSlot> make=n=>{
            var linux=new[]{n};
            var text=common+"7.0.0-"+n+"-generic\n"+Guid.NewGuid().ToString("N")+"\n"+MigrationKit.Hash(linux).Substring(0,32)+"\n";
            return new MintSlot(text,new byte[]{1},new byte[]{2},linux,new byte[]{4});
        };
        var old=make(40);
        var update=make(41);
        var esp=new Inventory.Part{Number=1,Id=old.Esp,Start=1048576,Size=256L<<20};
        var nv=new Firmware();
        nv.Vars["BootOrder"]=new byte[]{1,0};
        nv.Vars["BootCurrent"]=new byte[]{1,0};
        nv.Vars["Boot0001"]=BootEntry.EncodePath(esp.Id,esp.Start,esp.Size,"Windows Boot Manager",
            @"\EFI\Microsoft\Boot\bootmgfw.efi");
        Refuse(()=>WindowsUefi.RequireSecureBoot(nv));
        nv.Vars["SecureBoot"]=new byte[]{1};
        nv.Vars["SetupMode"]=new byte[]{1};
        Refuse(()=>WindowsUefi.RequireSecureBoot(nv));
        nv.Vars["SetupMode"]=new byte[]{0};
        WindowsUefi.RequireSecureBoot(nv);
        old.Pair(update);
        Refuse(()=>old.Pair(old));
        Refuse(()=>old.Pair(make(40)));
        var root=Directory.CreateDirectory(Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N"))).FullName;
        try {
            BitLockerCases(root,common,old);
            SessionCases(root,old);
            ReviewedCases(root,old,update);
            PreviewCases(root);
            string closed=Path.Combine(root,"closed"),pending=Path.Combine(root,"mint-request");
            File.WriteAllText(closed,old.Image+"\n");
            Refuse(()=>old.Review(root,null));
            old.Arm(root,null,update,()=>{});
            Refuse(()=>update.Arm(root,null,old,()=>{}));
            Refuse(()=>update.Revoke(root,()=>{}));
            var stale=File.ReadAllText(pending);
            old.Revoke(root,()=>{});
            old.Arm(root,null,update,()=>{});
            var used=File.ReadAllText(pending);
            Check(stale!=used);
            File.Delete(pending);
            File.WriteAllText(closed,"mint-checked "+used);
            Func<string,string> capture=record=>"Kernel is locked down from EFI Secure Boot\nUNSPLIT-CLOSED "+
                MigrationKit.Hash(Encoding.ASCII.GetBytes(record))+"\n";
            string serial=capture(used);
            Refuse(()=>old.Review(root,capture(stale)));
            Refuse(()=>old.Review(root,serial+"STOP"));
            Refuse(()=>update.Review(root,serial));
            Refuse(()=>update.Arm(root,null,old,()=>{}));
            var failure=Path.Combine(root,"stop09-abc.txt");
            File.WriteAllText(failure,"late failure");
            Refuse(()=>old.Review(root,serial));
            File.Delete(failure);
            old.Review(root,serial);
            old.Stage(root,100L<<20);
            Refuse(()=>update.Stage(root,24L<<20));
            int writes=0;
            Refuse(()=>update.Stage(root,100L<<20,(path,data)=>{
                if(++writes==3)throw new IOException();
                MigrationKit.Create(path,data);
            }));
            old.Verify(root);
            Refuse(()=>update.Verify(root));
            Check(!File.Exists(Path.Combine(root,update.Folder,"shimx64.efi")));
            update.Stage(root,100L<<20);
            update.Stage(root,0);
            old.Verify(root);
            update.Queue(nv,esp,512,root);
            var selection=nv.Read("BootNext");
            Check(selection!=null);
            old.Cancel(nv,esp,512);
            Check(nv.Read("BootNext").SequenceEqual(selection));
            Refuse(()=>old.Queue(nv,esp,512,root));
            Refuse(()=>update.Retire(nv,esp,512,root,old,root,serial));
            update.Cancel(nv,esp,512);
            Check(nv.Read("BootNext")==null);
            old.Queue(nv,esp,512,root);
            nv.Vars.Remove("BootNext"); // firmware consumed the once-only selection
            var fallback=old.Existing(old.Entry(nv,esp,512));
            Check(fallback.HasValue);
            Refuse(()=>update.Retire(nv,esp,512,root,old,root,null));
            Refuse(()=>old.Retire(nv,esp,512,root,update,root,serial));
            update.Retire(nv,esp,512,root,old,root,serial);
            Check(!Directory.Exists(Path.Combine(root,update.Folder)));
            Check(old.Existing(old.Entry(nv,esp,512))==fallback);
            Check(nv.Read("BootOrder").SequenceEqual(new byte[]{1,0}));
            old.Verify(root);
            update.Stage(root,100L<<20);
            File.WriteAllBytes(Path.Combine(root,update.Folder,"linux.efi"),new byte[]{9});
            Refuse(()=>update.Stage(root,100L<<20));
            Refuse(()=>update.Retire(nv,esp,512,root,old,root,serial));
            Refuse(()=>update.Queue(nv,esp,512,root));
            old.Verify(root);
        } finally { Directory.Delete(root,true); }
        Console.WriteLine("PASS paired staging, interruption, refusal and independent fallback");
    }
    static void SessionCases(string root,MintSlot slot) {
        string folder=Directory.CreateDirectory(Path.Combine(root,"image")).FullName;
        string state=Directory.CreateDirectory(Path.Combine(root,"state")).FullName;
        string ticket=Path.Combine(state,"last-request"),closed=Path.Combine(folder,"closed");
        string report="stop09-"+Guid.NewGuid()+".txt",original=Path.Combine(folder,report);
        string archived=Path.Combine(folder,"reviewed-"+report),pending=Path.Combine(folder,"mint-request");
        string reason="unmount child filesystem (exit 32)\n";
        File.WriteAllText(Path.Combine(folder,"complete"),slot.Token+"\n");
        File.WriteAllText(closed,slot.Image+"\n");
        File.WriteAllText(original,"different\n");
        Action cancel=()=>MintSession.CancelPending(folder,ticket,slot,report);
        Action restore=()=>MintSession.RestorePreview(folder,ticket,slot,report);
        Action<string> queue=c=>MintSession.Prepare(folder,ticket,slot,report,c,()=>{});
        Refuse(()=>queue(null));
        File.WriteAllText(original,reason);
        File.WriteAllText(archived,reason);
        Refuse(()=>queue(null));
        File.Delete(archived);
        MintSession.Incident(folder,report,true);
        cancel(); // interrupted after archiving but before publishing a ticket
        Refuse(()=>MintSession.Prepare(folder,ticket,slot,report,null,()=>{throw new IOException();}));
        Check(File.Exists(pending) && !File.Exists(original));
        Refuse(restore);
        cancel();
        cancel();
        Check(MigrationKit.Matches(original,reason) && MigrationKit.Matches(closed,slot.Image+"\n") &&
            !File.Exists(ticket) && !File.Exists(pending));
        string code=null;
        for(int i=0;i<3;i++) {
            Check(MintSession.ReturnCode(slot,folder,ticket,()=>code)==code);
            queue(code);
            string request=File.ReadAllText(pending);
            Check(MigrationKit.Matches(ticket,request) && MigrationKit.Matches(archived,reason));
            if(i==1) {
                cancel();
                Check(MintSession.ReturnCode(slot,folder,ticket,()=>code)==code);
                queue(code);
                Check(!MigrationKit.Matches(pending,request));
                request=File.ReadAllText(pending);
            }
            File.Delete(pending);
            File.WriteAllText(closed,"mint-checked "+request);
            Refuse(()=>MintSession.ReturnCode(slot,folder,ticket,()=>code));
            code=MigrationKit.Hash(Encoding.ASCII.GetBytes(request)).Substring(0,16);
            Check(MintSession.ReturnCode(slot,folder,ticket,()=>code.ToUpperInvariant())==code.ToUpperInvariant());
            cancel(); // firmware consumed the request, no rollback of a clean session
            Check(MigrationKit.Matches(ticket,request));
        }
        foreach(var name in new[]{"active09","restart.req","switch","stop09-new.txt","mint-request"}) {
            File.WriteAllText(Path.Combine(folder,name),"");
            Refuse(restore);
            if(name=="active09" || name.StartsWith("stop09-"))MintSession.CheckNoSwitch(folder);
            else Refuse(()=>MintSession.CheckNoSwitch(folder));
            File.Delete(Path.Combine(folder,name));
        }
        string last=File.ReadAllText(closed);
        File.Delete(closed);
        MintSession.CheckNoSwitch(folder);
        Refuse(restore);
        File.WriteAllText(closed,"mint-checked "+slot.Request("other"));
        Refuse(restore);
        File.WriteAllText(closed,last);
        restore();
        restore();
        Check(MigrationKit.Matches(original,reason) && MigrationKit.Matches(ticket+".returned",last) &&
            MigrationKit.Matches(closed,slot.Image+"\n") && !File.Exists(archived));
        Refuse(()=>queue(null));
        Refuse(()=>MintSession.ReturnCode(slot,folder,ticket,()=>code));
        Refuse(cancel);
        Console.WriteLine("PASS interrupted session, cancellation, three linked tickets and read-only recovery");
    }
    static void ReviewedCases(string root,MintSlot slot,MintSlot other) {
        foreach(uint result in new uint[]{0,1,2,3,4,5,6,7,8,999})
            Check(MintSession.CleanScan(0u,result,null)==(result==0 || result==4));
        Check(!MintSession.CleanScan(0u,null,null) && !MintSession.CleanScan(null,0u,null) &&
            !MintSession.CleanScan(1u,0u,null) && !MintSession.CleanScan(0u,0u,"job"));
        string folder=Directory.CreateDirectory(Path.Combine(root,"review")).FullName;
        string ticket=Path.Combine(root,"last-request"),closed=Path.Combine(folder,"closed");
        string report="stop09-"+Guid.NewGuid()+".txt",pending=Path.Combine(folder,"mint-request");
        string legacy=slot.Image+"\n",request=slot.Request(legacy),receipt="mint-checked "+request;
        string digest=MigrationKit.Hash(Encoding.ASCII.GetBytes(receipt)),archive=ticket+".unwitnessed-"+digest;
        File.WriteAllText(Path.Combine(folder,"complete"),slot.Token+"\n");
        File.WriteAllText(Path.Combine(folder,"reviewed-"+report),"unmount child filesystem (exit 32)\n");
        File.WriteAllText(ticket+".legacy",legacy);
        File.WriteAllText(ticket,request);
        File.WriteAllText(closed,receipt);
        int queued=0;
        Action queue=()=>queued++;
        Action retry=()=>MintSession.Rescan(folder,ticket,slot,report,digest,()=>true,()=>{},queue);
        Action cancel=()=>MintSession.CancelPending(folder,ticket,slot,report);
        Refuse(()=>MintSession.ReturnCode(slot,folder,ticket,()=>null));
        Refuse(()=>MintSession.Rescan(folder,ticket,other,report,digest,()=>true,()=>{},queue));
        foreach(string pin in new[]{null,"",new string('a',64)})
            Refuse(()=>MintSession.Rescan(folder,ticket,slot,report,pin,()=>true,()=>{},queue));
        Refuse(()=>MintSession.Rescan(folder,ticket,slot,report,digest,()=>false,()=>{},queue));
        Refuse(()=>MintSession.Rescan(folder,ticket,slot,report,digest,()=>{throw new IOException();},()=>{},queue));
        Refuse(()=>MintSession.Rescan(folder,ticket,slot,report,digest,()=>true,()=>{throw new IOException();},queue));
        foreach(string path in new[]{ticket+".returned",ticket+".prior",pending,Path.Combine(folder,"active09"),
                                    Path.Combine(folder,"switch"),Path.Combine(folder,"restart.req"),Path.Combine(folder,"STOP09-new")}) {
            Refuse(()=>MintSession.Rescan(folder,ticket,slot,report,digest,()=>true,()=>File.WriteAllText(path,""),queue));
            File.Delete(path);
        }
        foreach(string path in new[]{ticket,ticket+".legacy",closed,Path.Combine(folder,"complete")}) {
            string saved=File.ReadAllText(path);
            Refuse(()=>MintSession.Rescan(folder,ticket,slot,report,digest,()=>true,()=>File.WriteAllText(path,"other"),queue));
            File.WriteAllText(path,saved);
        }
        MintSession.Rescan(folder,ticket,slot,report,digest,()=>true,()=>{},null);
        Check(queued==0 && !File.Exists(pending) && !File.Exists(archive) && MigrationKit.Matches(ticket,request));
        File.WriteAllText(archive,"conflict");
        Refuse(retry);
        File.Delete(archive);
        Refuse(()=>MintSession.Rescan(folder,ticket,slot,report,digest,()=>true,()=>{},()=>{throw new IOException();}));
        Check(MigrationKit.Matches(archive,receipt) && MigrationKit.Matches(ticket+".prior",request));
        string first=File.ReadAllText(pending);
        cancel();
        Refuse(()=>MintSession.ReturnCode(slot,folder,ticket,()=>null));
        retry();
        Refuse(retry);
        string next=File.ReadAllText(pending);
        Check(queued==1 && next!=first && next.EndsWith(" "+digest+"\n",StringComparison.Ordinal) &&
            MigrationKit.Matches(ticket,next) && MigrationKit.Matches(closed,receipt));
        File.Delete(pending);
        File.WriteAllText(closed,"mint-checked "+next);
        Refuse(retry); // even a clean, completed later session needs a new review
        Refuse(()=>slot.Review(folder,null));
        digest=MigrationKit.Hash(File.ReadAllBytes(closed));
        retry();
        cancel();
        retry();
        cancel();
        Check(queued==3 && MigrationKit.Matches(archive,receipt) && MigrationKit.Matches(ticket,next));
        Console.WriteLine("PASS bound recovery, scan failures, rechecks, unwitnessed archive, cancellation and replay refusal");
    }
    static void PreviewCases(string root) {
        var bytes=new byte[]{1,2,3};
        var pc=new Inventory { Admin=true,Windows11=true,Volume="C:",SupportedDisk=true,
            Sector=512,OS=2,DiskId=Guid.NewGuid() };
        for(int i=0;i<6;i++)pc.Parts.Add(new Inventory.Part{Id=Guid.NewGuid(),Number=i+1,
            Start=(i+1)*1048576,Size=1048576,Type=i==0?Inventory.Esp:i==3?Inventory.Recovery:Inventory.Data,
            SystemPartition=i==0});
        string report="stop09-"+Guid.NewGuid()+".txt",token=new string('a',64);
        string text="Preview-1\n"+pc.Parts[0].Id+"\n"+pc.Parts[2].Id+"\n"+Guid.NewGuid()+
            "\n7.0.0-44-generic\n"+MigrationKit.Hash(bytes).Substring(0,32)+"\n"+report+"\n";
        var layout=MintPreview.Layout(pc);
        Func<string,MintPreview> parse=data=>new MintPreview(data,token,layout,bytes,bytes,bytes,bytes);
        Refuse(()=>parse(text.Replace("Preview-1","Mint-2")));
        Refuse(()=>parse(text.Replace(report,"../"+report)));
        var preview=parse(text);
        preview.CheckDisk(pc);
        pc.Parts[4].Size+=512;
        Refuse(()=>preview.CheckDisk(pc));
        pc.Parts[4].Size-=512;
        pc.DiskId=Guid.NewGuid();
        Refuse(()=>preview.CheckDisk(pc));
        var esp=pc.Parts[0];
        var nv=new Firmware();
        nv.Vars["BootOrder"]=new byte[]{1,0};
        nv.Vars["BootCurrent"]=new byte[]{1,0};
        nv.Vars["Boot0001"]=BootEntry.EncodePath(esp.Id,esp.Start,esp.Size,"Windows Boot Manager",
            @"\EFI\Microsoft\Boot\bootmgfw.efi");
        nv.Vars["SecureBoot"]=new byte[]{1};
        nv.Vars["SetupMode"]=new byte[]{0};
        Check(preview.RemainingSpaceNeeded(root,bytes)==preview.SpaceNeeded);
        Refuse(()=>preview.Prepare(nv,esp,run=>{run(root);throw new IOException("dismount");},
            path=>100L<<20,()=>{}));
        Check(nv.Read("BootNext")==null && nv.Read("Boot0100")==null);
        var owner=OwnerTrial.Entry(nv,esp,512,bytes);
        var folder=Path.Combine(root,OwnerTrial.Folder(bytes));
        Check(preview.RemainingSpaceNeeded(root,bytes)==(24L<<20)+2*bytes.Length);
        Refuse(()=>OwnerTrial.Stage(folder,24L<<20,bytes,bytes));
        Directory.CreateDirectory(folder);
        File.WriteAllBytes(Path.Combine(folder,"mmx64.efi"),bytes);
        OwnerTrial.Stage(folder,(24L<<20)+bytes.Length,bytes,bytes);
        OwnerTrial.Stage(folder,0,bytes,bytes);
        Check(preview.RemainingSpaceNeeded(root,bytes)==(24L<<20));
        owner.QueueFromWindows(257,esp,512);
        Refuse(()=>preview.Prepare(nv,esp,run=>run(root),path=>0,()=>{}));
        preview.Cancel(nv,esp,512);
        Refuse(()=>preview.Cleanup(nv,esp,bytes,root));
        Check(nv.Read("BootNext").SequenceEqual(BitConverter.GetBytes((ushort)257)));
        owner.CancelNext(257);
        preview.Prepare(nv,esp,run=>run(root),path=>0,()=>{});
        preview.Cancel(nv,esp,512);
        File.WriteAllText(Path.Combine(folder,"foreign"),"");
        Refuse(()=>preview.Cleanup(nv,esp,bytes,root));
        preview.Verify(root);
        Check(nv.Read("Boot0100")!=null && nv.Read("Boot0101")!=null);
        File.Delete(Path.Combine(folder,"foreign"));
        nv.Vars["BootOrder"]=new byte[]{1,0,0,1};
        Refuse(()=>preview.Cleanup(nv,esp,bytes,root));
        nv.Vars["BootOrder"]=new byte[]{1,0};
        preview.Cleanup(nv,esp,bytes,root);
        preview.Cleanup(nv,esp,bytes,root);
        Check(nv.Read("Boot0100")==null && nv.Read("Boot0101")==null && nv.Read("Boot0001")!=null &&
            !Directory.Exists(folder) && !Directory.Exists(Path.Combine(root,preview.Folder)));
        Console.WriteLine("PASS preview dismount failure, approval space, collision and targeted cleanup");
        string dir=Directory.CreateDirectory(Path.Combine(root,"records")).FullName;
        File.WriteAllText(Path.Combine(dir,"complete"),token+"\n");
        File.WriteAllText(Path.Combine(dir,"closed"),preview.Image+"\n");
        Refuse(()=>preview.CheckRecords(dir));
        File.WriteAllText(Path.Combine(dir,report),"unmount child filesystem (exit 32)\n");
        preview.CheckRecords(dir);
        foreach(var name in new[]{"switch","active09","restart.req","mint-request","stop09-new.txt"}) {
            File.WriteAllText(Path.Combine(dir,name),"");
            Refuse(()=>preview.CheckRecords(dir));
            File.Delete(Path.Combine(dir,name));
        }
        File.WriteAllText(Path.Combine(dir,report),"unmount child filesystem (exit 31)\n");
        Refuse(()=>preview.CheckRecords(dir));
        Directory.Delete(dir,true);
    }
}
