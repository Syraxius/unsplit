using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text;

class NativeTests {
    sealed class Firmware : IUefi {
        public Dictionary<string,byte[]> Values=new Dictionary<string,byte[]> {{"BootOrder",new byte[]{1,0,2,0}}};
        internal bool ReadbackFault;
        public byte[] Read(string name) {
            if(name=="BootNext" && ReadbackFault && Values.ContainsKey(name))throw new IOException("Lost readback");
            return Values.ContainsKey(name)?Values[name]:null;
        }
        public void Write(string name,byte[] data) {
            if(data.Length==0) Values.Remove(name);
            else Values[name]=data;
        }
    }
    static void Expect(bool ok) { if(!ok) throw new Exception("Native test failed"); }
    static void Reject(Action action) {
        try { action(); } catch(InvalidDataException) { return; } catch(IOException) { return; }
        throw new Exception("Unsafe input accepted");
    }
    static void Write(string path,byte[] bytes) {
        using(var file=new FileStream(path,FileMode.CreateNew,FileAccess.Write)) file.Write(bytes,0,bytes.Length);
    }
    static void Main(string[] args) {
        var hostId=new Guid("a2000000-1234-1234-1234-123456789abc");
        RestartRequest.CheckUpdates(()=>false,()=>false);
        Reject(()=>RestartRequest.CheckUpdates(()=>false,()=>null));
        Reject(()=>RestartRequest.CheckUpdates(()=>false,()=>{throw new UnauthorizedAccessException();}));
        Reject(()=>RestartRequest.CheckUpdates(()=>{throw new UnauthorizedAccessException();},()=>false));
        foreach(bool servicing in new[]{true,false}) {
            bool called=false;
            try {
                RestartRequest.CheckUpdates(()=>servicing,()=>{called=true;return !servicing;});
                throw new Exception("Pending restart accepted");
            } catch(InvalidOperationException) { Expect(called!=servicing); }
        }
        Expect(Inventory.EncryptionState(1,100,1)=="BitLocker protected");
        Expect(Inventory.EncryptionState(0,0,0)=="Decrypted");
        var home=new Inventory { WindowsSku=101, Encryption="BitLocker protected" };
        Expect(home.NativeEncryptionMessage().StartsWith("Device Encryption"));
        home.WindowsSku=48;
        Expect(home.NativeEncryptionMessage().StartsWith("BitLocker"));
        home.Encryption=Inventory.EncryptionState(1,100,0);
        Expect(home.NativeEncryptionMessage().Contains("suspended"));
        home.Encryption="Unknown";
        Expect(home.NativeEncryptionMessage().Contains("verify"));
        var protectedPc=new Inventory { SecureBoot="On", Encryption="BitLocker protected" };
        Expect(!protectedPc.HibernateOff);
        protectedPc.HibernationEnabled=true;
        Expect(!protectedPc.HibernateOff);
        protectedPc.HibernationEnabled=false;
        Expect(protectedPc.HibernateOff);
        Expect(!ProtectedSetup.Accepts(protectedPc,true));
        protectedPc.HasExternalKey=true;
        Expect(ProtectedSetup.Accepts(protectedPc,true) && !ProtectedSetup.Accepts(protectedPc,false));
        protectedPc.SecureBoot="Unknown";
        Expect(!ProtectedSetup.Accepts(protectedPc,true));
        protectedPc.SecureBoot="On";
        protectedPc.Encryption="Decrypted";
        Expect(ProtectedSetup.Accepts(protectedPc,false) && !ProtectedSetup.Accepts(protectedPc,true));
        foreach(int[] state in new[]{new[]{1,100,0},new[]{1,100,2},new[]{1,99,1},
            new[]{2,100,1},new[]{3,0,0},new[]{0,0,1},new[]{0,100,0}})
            Expect(Inventory.EncryptionState(state[0],state[1],state[2])=="Encrypted or changing");
        var rootId=new Guid("b2000000-1234-1234-1234-123456789abc");
        DateTime timestamp=DateTime.FromFileTimeUtc(134123456789012345L);
        Guid nonce=new Guid("00000000000000000000000000000001");
        Expect(Encoding.ASCII.GetString(RestartRequest.Encode(hostId,rootId,timestamp,nonce,256,"U+000"))==
            "Unsplit-2 a2000000-1234-1234-1234-123456789abc b2000000123412341234123456789abc 134123456789012345 00000000000000000000000000000001 0100 U+000\n");
        try { RestartRequest.Encode(Guid.Empty,rootId,timestamp,nonce,256,"U+000");throw new Exception("Missing partition accepted"); }
        catch(ArgumentException) {}
        try { RestartRequest.Encode(hostId,rootId,timestamp.ToLocalTime(),nonce,256,"U+000");throw new Exception("Local time accepted"); }
        catch(ArgumentException) {}
        if(args.Length==3 && (args[0]=="--extract" || args[0]=="--extract-dual")) {
            var app=Assembly.LoadFile(Path.GetFullPath(args[1]));
            var resources=new[]{"iso-vm.py","iso-copy.py","native.efi","checksums"};
            if(args[0]=="--extract-dual")resources=resources.Concat(new[]{"iso-restart.py","restart.efi","iso-secure.py"}).ToArray();
            Expect(new HashSet<string>(app.GetManifestResourceNames()).SetEquals(resources));
            foreach(var name in new[]{"ManagePage","MigrationAction","CopyState","MintMedia","NativeUiTests"})
                Expect(app.GetType(name)==null);
            var hidden=BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.Instance|BindingFlags.Static;
            Expect(app.GetType("Inventory").GetMethod("Sample",hidden)==null);
            Expect(app.GetType("Planner").GetMethod("TestIsoScreens",hidden)==null);
            foreach(var name in resources)
                using(var s=app.GetManifestResourceStream(name))
                using(var dst=new FileStream(Path.Combine(args[2],name),FileMode.CreateNew)) s.CopyTo(dst);
            return;
        }
        if(args.Length==6 && args[0]=="--emit") {
            var image=NativeImage.Read(args[1]);
            image.CheckRoot(Path.Combine(args[1],"system.raw"));
            Write(Path.Combine(args[5],"paired.efi"),NativeImage.Pair(File.ReadAllBytes(args[2]),Guid.Parse(args[3])));
            Write(Path.Combine(args[5],"menu.env"),new MenuSettings().Encode());
            Write(Path.Combine(args[5],"ready.env"),image.Settings(Guid.Parse(args[4])));
            Write(Path.Combine(args[5],"checksums"),image.Checksums("os01"));
            return;
        }
        Expect(args.Length==0);
        var esp=Guid.NewGuid();
        string id=Guid.NewGuid().ToString();
        string sha=new string('a',64);
        string manifest="unsplit-native-1\n"+id+"\n6.12.0-test\nTest Linux (1)\n16\n"+String.Concat(Enumerable.Repeat(sha+"\n",4));
        Func<string,NativeImage> decode=s=>new NativeImage(Encoding.ASCII.GetBytes(s));
        var im=decode(manifest);
        string tag=MigrationKit.Hash(Encoding.ASCII.GetBytes("import-"+im.Token+" "+sha));
        var fields=new[]{"Linux","16",sha};
        Expect(NativeSetup.MatchesImport(im.Token,fields,im,tag));
        Expect(!NativeSetup.MatchesImport(new string('b',32),fields,im,tag));
        Expect(!NativeSetup.MatchesImport(im.Token,new[]{"Linux","17",sha},im,tag));
        Expect(!NativeSetup.MatchesImport(im.Token,new[]{"Linux","16",new string('1',64)},im,tag));
        Expect(!NativeSetup.MatchesImport(im.Token,fields,im,sha));
        foreach(var bad in new[]{"Test\nus_part=bad","'$root","a/b","",new string('x',57),"$cmd"})
            Reject(()=>decode(manifest.Replace(im.Title,bad)));
        foreach(var bad in new[]{"015","140","-1","016","16.0"})
            Reject(()=>decode(manifest.Replace("\n16\n","\n"+bad+"\n")));
        Reject(()=>decode(manifest.Replace(sha,"0")));
        Reject(()=>decode(manifest.Replace(id,Guid.Empty.ToString())));
        Reject(()=>decode(manifest+"extra"));
        Reject(()=>im.Settings(Guid.Empty));
        Reject(()=>NativeSetup.Stage("../x"));
        foreach(var bad in new[]{"00","17","01\n","../","01=bad","1"})Reject(()=>NativeSetup.Once(bad));
        Expect(NativeSetup.Once("01").Length==1024 && Encoding.ASCII.GetString(NativeSetup.Once("01")).StartsWith("# GRUB Environment Block\nus_once=01\n"));
        Expect(NativeSetup.Once("consumed").Length==1024 && NativeSetup.Once("menu").Length==1024);
        var preferences=new MenuSettings();
        Expect(preferences.Remember && preferences.Delay=="5" && preferences.Default=="windows");
        foreach(var wait in MenuSettings.Delays) {
            preferences.Delay=wait;
            preferences.Default="16";
            preferences.Last="01";
            var round=MenuSettings.Decode(preferences.Encode());
            Expect(round.Last=="01" && round.Default=="16" && round.Delay==wait);
            round.Forget("01");
            Expect(round.Last=="windows" && round.Default=="16");
            round.Forget("16");
            Expect(round.Default=="windows");
        }
        foreach(var invalid in new[]{"17","0","00","windows\n","01=bad",""}) {
            Reject(()=>new MenuSettings {Last=invalid}.Encode());
            Reject(()=>new MenuSettings {Default=invalid}.Encode());
        }
        Reject(()=>new MenuSettings {Delay="0"}.Encode());
        Reject(()=>MenuSettings.Decode(new byte[1024]));
        Reject(()=>MenuSettings.Decode(new byte[1023]));
        var tmp=Directory.CreateDirectory(Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString())).FullName;
        var request=Path.Combine(tmp,"restart.req");
        var intent=RestartRequest.Encode(hostId,rootId,timestamp,nonce,256,"U+000");
        var journal=Path.Combine(tmp,"switch");
        foreach(var target in new[]{journal,request,Path.Combine(tmp,"owner.pending")}) {
            string partial=null;
            Reject(()=>RestartRequest.PublishRecord(target,intent,(path,bytes)=>{
                partial=path;
                File.WriteAllBytes(path,bytes.Take(8).ToArray());
                throw new IOException("Interrupted before flush");
            }));
            Expect(!File.Exists(target) && File.Exists(partial));
            File.Delete(partial);
            Reject(()=>RestartRequest.PublishRecord(target,intent,(path,bytes)=>{
                partial=path;
                MigrationKit.Create(path,bytes);
                File.WriteAllText(target,"foreign");
            }));
            Expect(File.ReadAllText(target)=="foreign");
            File.Delete(target);File.Delete(partial);
        }
        var receipt=Path.Combine(tmp,"closed");
        var store=new Firmware();
        var transient=new BootEntry(store,new byte[]{42});
        Action<Action> publish=queue=>RestartRequest.Publish(tmp,hostId,rootId,intent,queue,transient.CancelOwnedNext);
        Action cancel=()=>RestartRequest.Cancel(tmp,hostId,rootId,transient.CancelOwnedNext);
        try {
            Reject(()=>publish(()=>{throw new IOException("Firmware busy");}));
            Expect(!File.Exists(request) && !File.Exists(journal));
            publish(()=>Expect(File.ReadAllBytes(request).SequenceEqual(intent) &&
                File.ReadAllBytes(journal).SequenceEqual(intent)));
            Reject(()=>publish(()=>{throw new Exception("Duplicate queued");}));
            Reject(()=>RestartRequest.Cancel(tmp,hostId,Guid.NewGuid(),transient.CancelOwnedNext));
            Expect(File.ReadAllBytes(request).SequenceEqual(intent));
            cancel();
            Expect(!File.Exists(request) && !File.Exists(journal));
            store.ReadbackFault=true;
            Reject(()=>publish(()=>transient.Queue(256)));
            Expect(!File.Exists(request) && File.Exists(journal) && store.Values.ContainsKey("BootNext"));
            store.ReadbackFault=false;
            store.Values["Boot0100"]=new byte[]{99};
            Reject(cancel);
            Expect(File.Exists(journal) && store.Read("BootNext")!=null);
            store.Values["Boot0100"]=new byte[]{42};
            cancel();
            Expect(!File.Exists(journal) && store.Read("BootNext")==null);
            publish(()=>transient.Queue(256));
            store.Values["BootNext"]=new byte[]{2,0};
            cancel();
            Expect(store.Read("BootNext")[0]==2 && !File.Exists(journal));
            store.Values.Remove("BootNext");
            publish(()=>{});
            File.Delete(request);
            byte[] checkedBytes=Encoding.ASCII.GetBytes("ext4-checked "+Encoding.ASCII.GetString(intent));
            File.WriteAllBytes(receipt,checkedBytes);
            Expect(RestartRequest.Ext4Checked(tmp,hostId,rootId));
            var serial="Kernel is locked down from EFI Secure Boot mode\r\nUNSPLIT-CLOSED "+
                MigrationKit.Hash(intent)+"\r\n";
            RestartRequest.CheckFinalClose(tmp,hostId,rootId,serial);
            string proof=Path.Combine(tmp,"closed.dat");
            var expectedProof=RestartRequest.ExpectedProof(tmp,hostId,rootId);
            Expect(expectedProof==MigrationKit.Hash(intent)+"\n");
            Reject(()=>RestartRequest.CheckProof(proof,expectedProof));
            File.WriteAllText(proof,new string('0',64)+"\n");
            RestartRequest.CheckProof(proof,null);
            Reject(()=>RestartRequest.CheckProof(proof,expectedProof));
            File.WriteAllText(proof,expectedProof);
            RestartRequest.CheckProof(proof,expectedProof);
            Reject(()=>RestartRequest.CheckProof(proof,null));
            File.Delete(proof);
            foreach(var invalid in new[]{null,"",serial+serial,serial+"STOP 09 shutdown",
                    serial.Trim(),serial.Replace(MigrationKit.Hash(intent),new string('0',64))})
                Reject(()=>RestartRequest.CheckFinalClose(tmp,hostId,rootId,invalid));
            Reject(cancel);
            intent=RestartRequest.Encode(hostId,rootId,timestamp,Guid.NewGuid(),256,"L-480");
            publish(()=>{});
            Expect(!RestartRequest.Ext4Checked(tmp,hostId,rootId));
            Reject(()=>RestartRequest.ExpectedProof(tmp,hostId,rootId));
            Reject(()=>RestartRequest.CheckFinalClose(tmp,hostId,rootId,serial));
            cancel();
            Expect(!RestartRequest.Ext4Checked(tmp,hostId,rootId));
            publish(()=>{});
            File.Delete(request);
            File.WriteAllBytes(receipt,checkedBytes);
            Reject(()=>RestartRequest.Ext4Checked(tmp,hostId,rootId));
            File.Delete(receipt);
            cancel();
            Reject(()=>publish(()=>{
                File.WriteAllText(request,"different");
                throw new IOException("Concurrent change");
            }));
            Expect(File.ReadAllText(request)=="different");
            Reject(cancel);
            Expect(File.ReadAllText(request)=="different");
        } finally {File.Delete(request);File.Delete(journal);File.Delete(receipt);}
        try {
            preferences.Save(tmp);
            preferences.Remember=false;preferences.Save(tmp);
            Expect(!MenuSettings.Read(tmp).Remember);
        } finally {File.Delete(Path.Combine(tmp,"menu.env"));Directory.Delete(tmp);}
        Expect(NativeImage.Ceiling(111L<<30)==69L<<30);
        Expect(NativeImage.Ceiling(2L<<40)==1L<<40);
        Reject(()=>NativeImage.Ceiling(42L<<30));
        var dataBlocks=new byte[262151];
        dataBlocks[65536]=34;dataBlocks[129190]=45;
        using(var output=new MemoryStream()) {
            NativeImage.SparseCopy(new MemoryStream(dataBlocks),output,dataBlocks.Length);
            Expect(dataBlocks.SequenceEqual(output.ToArray()));
            Reject(()=>NativeImage.SparseCopy(new MemoryStream(),output,1));
        }
        Expect(NativeSetup.ExactName("Debian 13","Debian 13"));
        foreach(var typed in new[]{"debian 13","Debian"," Debian 13","Debian 13 ","","Debian 13\n"})
            Expect(!NativeSetup.ExactName("Debian 13",typed));
        Reject(()=>NativeSetup.ImportFolder(".."));
        Reject(()=>NativeSetup.ImportFolder(new string('a',32)+"\n"));
        Expect(NativeSetup.ImportSize(new LinuxUsage {Used=80L<<30})==96);
        Expect(NativeSetup.ImportSize(new LinuxUsage {Used=1L<<30})==16);
        Expect(NativeSetup.ImportSize(new LinuxUsage {Used=128L<<30})>128);
        var sample=Inventory.Sample();
        Reject(()=>sample.CopyOfflineRoot(sample.Parts.Last(),"test.raw"));
        foreach(var bad in new[]{"os00","os17","os01/../","os01\n"}) Reject(()=>im.Checksums(bad));
        Expect(Encoding.ASCII.GetString(im.Checksums("os16")).Contains("  /EFI/UnsplitOS/os16/kernel\n"));
        Expect(im.Settings(esp).Length==1024 && Encoding.ASCII.GetString(im.Settings(esp)).Contains("us_part="+esp+"\n"));
        string marker=Guid.Empty.ToString();
        foreach(string text in new[]{"no-marker",marker+marker})
            Reject(()=>NativeImage.Pair(Encoding.ASCII.GetBytes(text),esp));
        Expect(Encoding.ASCII.GetString(NativeImage.Pair(Encoding.ASCII.GetBytes(marker),esp))==esp.ToString());
        var nv=new Firmware();
        string label="Unsplit Linux";
        var data=BootEntry.EncodePath(esp,1048576,104857600,label,@"\EFI\UnsplitOS\menu.efi",3,4096);
        int offset=6+(label.Length+1)*2;
        Expect(BitConverter.ToInt32(data,offset+4)==3 && BitConverter.ToInt64(data,offset+8)==256);
        var boot=new BootEntry(nv,data);
        var slot=boot.Allocate();
        var order=nv.Read("BootOrder");
        var system=new Inventory.Part{Id=esp,Start=1048576,Size=104857600,Number=3};
        Reject(()=>boot.RequireWindowsDefault(system,4096));
        var manager=BootEntry.EncodePath(esp,system.Start,system.Size,"Windows Boot Manager",
            @"\EFI\Microsoft\Boot\bootmgfw.efi",3,4096).Concat(new byte[]{8,9}).ToArray();
        nv.Write("Boot0002",manager);
        nv.Write("BootCurrent",new byte[]{2,0});
        Reject(()=>boot.RequireWindowsDefault(system,4096));
        Reject(()=>boot.QueueFromWindows(slot,system,4096));
        Expect(nv.Read("BootNext")==null && !boot.Matches(slot));
        Expect(nv.Read("BootOrder").SequenceEqual(order));
        nv.Write("BootCurrent",new byte[]{1,0});
        nv.Write("Boot0001",data);
        Reject(()=>boot.RequireWindowsDefault(system,4096));
        nv.Write("Boot0001",manager);
        Reject(()=>boot.RequireWindowsDefault(system,512));
        boot.RequireWindowsDefault(system,4096);
        Reject(()=>boot.QueueFromWindows(2,system,4096));
        boot.QueueFromWindows(slot,system,4096);
        Reject(()=>boot.QueueFromWindows(slot,system,4096));
        Reject(()=>boot.RequireWindowsDefault(system,4096));
        Expect(nv.Read("BootOrder").SequenceEqual(order) && BitConverter.ToUInt16(nv.Read("BootNext"),0)==slot);
        Reject(()=>boot.Keep(slot));
        Reject(()=>boot.CancelNext((ushort)(slot+1)));
        Reject(()=>new BootEntry(nv,new byte[]{9}).CancelNext(slot));
        Expect(BitConverter.ToUInt16(nv.Read("BootNext"),0)==slot);
        boot.CancelNext(slot);
        Expect(nv.Read("BootNext")==null && nv.Read("BootOrder").SequenceEqual(order));
        boot.CancelNext(slot);
        Expect(boot.Matches(slot) && !boot.Registered(slot));
        boot.Keep(slot);
        Expect(boot.IsFirst(slot) && boot.Registered(slot));
        boot.Remove(slot);
        Expect(!boot.Matches(slot) && nv.Read("BootOrder").SequenceEqual(order));
        var temp=Directory.CreateDirectory(Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString())).FullName;
        try {
            Reject(()=>NativeSetup.Closed(im,temp));
            File.WriteAllText(Path.Combine(temp,"complete"),im.Token+"\n");
            Expect(!NativeSetup.Closed(im,temp));
            var closed=Path.Combine(temp,"closed");
            File.WriteAllText(closed,"other\n");
            Reject(()=>NativeSetup.Closed(im,temp));
            File.WriteAllText(closed,id+"\n");
            Expect(NativeSetup.Closed(im,temp));
            foreach(var name in new[]{"active09","stop09-test"}) {
                var path=Path.Combine(temp,name);
                File.WriteAllText(path,"");
                Reject(()=>NativeSetup.Closed(im,temp));
                File.Delete(path);
            }
        } finally { Directory.Delete(temp,true); }
        Console.WriteLine("PASS native image, boot metadata, closure and firmware lifecycle");
    }
}
