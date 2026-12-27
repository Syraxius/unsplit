using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
using System.Text;

// No firmware access. Optional inputs exercise the same paired constructors
// used by the installed app, without distributing machine-specific assets.
static class ProfileTests {
    static void Check(bool ok) {if(!ok)throw new Exception("Unexpected profile result.");}
    static byte[] Pack(params string[] names) {
        using(var output=new MemoryStream())
        using(var writer=new BinaryWriter(output)) {
            writer.Write(Encoding.ASCII.GetBytes("Unsplit-Boot-1\n"));
            writer.Write((byte)names.Length);
            foreach(var name in names) {
                writer.Write((byte)name.Length);
                writer.Write(Encoding.ASCII.GetBytes(name));
                writer.Write(1);
                writer.Write((byte)42);
            }
            return output.ToArray();
        }
    }
    static void Reject(byte[] data,string digest=null,bool full=false) {
        try {
            using(var source=new MemoryStream(data)) {
                if(full)new BootProfile(source,digest??MigrationKit.Hash(data));
                else BootProfile.Decode(source,digest??MigrationKit.Hash(data));
            }
        } catch(InvalidDataException) {return;}
          catch(EndOfStreamException) {return;}
        throw new Exception("Malformed profile accepted.");
    }
    sealed class Firmware : IUefi {
        readonly Dictionary<string,byte[]> values=new Dictionary<string,byte[]>();
        public byte[] Read(string name) { return values.ContainsKey(name)?values[name]:null; }
        public void Write(string name,byte[] bytes) {
            if(bytes.Length==0)values.Remove(name);
            else values[name]=bytes;
        }
    }
    static void Refuse(Action run) {
        try { run(); } catch(IOException) {return;} catch(InvalidDataException) {return;}
        throw new Exception("Unsafe signed operation accepted.");
    }
    static void Lifecycle(NativeProfile native,string root) {
        var menu=native.Menu;
        var nv=new Firmware();
        var esp=new Inventory.Part {Id=menu.Esp,Number=3,Start=2<<20,Size=280<<20};
        const long sector=4096;
        nv.Write("BootCurrent",new byte[]{1,0});
        nv.Write("BootOrder",new byte[]{1,0,2,0});
        nv.Write("Boot0001",BootEntry.EncodePath(esp.Id,esp.Start,esp.Size,"Windows Boot Manager",
            @"\EFI\Microsoft\Boot\bootmgfw.efi",3,sector));
        string efi=Path.Combine(root,"EFI"), dir=Path.Combine(root,"image");
        Directory.CreateDirectory(efi);
        Directory.CreateDirectory(dir);
        var closed=Path.Combine(dir,"closed");
        var proof=Path.Combine(menu.State(efi),"closed.dat");
        File.WriteAllBytes(closed,MintMenu.Initial(native.Image));
        File.WriteAllText(Path.Combine(dir,"complete"),native.Image.Token+"\n");
        Refuse(()=>menu.PrepareNative(efi,true,1024));
        menu.PrepareNative(efi,false,menu.SpaceNeeded+(2L<<20));
        Check(!Directory.EnumerateFileSystemEntries(efi).Any());
        menu.PrepareNative(efi,true,menu.SpaceNeeded+(2L<<20));
        menu.CheckReady(efi,dir,false);
        menu.Queue(nv,esp,sector,efi);
        Check(nv.Read("BootNext")!=null && nv.Read("BootOrder")[0]==1);
        nv.Write("BootNext",new byte[0]);
        Action promote=()=>menu.Promote(nv,esp,efi,dir,sector);
        Refuse(promote);
        string receipt="mint-checked Mint-Menu-1 "+menu.Image+" "+menu.Build+" "+Guid.NewGuid().ToString("N")+" ";
        File.WriteAllText(closed,receipt+menu.Seed+"\n");
        Refuse(promote);
        File.WriteAllText(proof,MigrationKit.Hash(File.ReadAllBytes(closed))+"\n");
        Refuse(()=>menu.Promote(nv,esp,efi,dir,512));
        promote();
        Check(nv.Read("BootOrder").Length==6);
        menu.InspectReturn(efi,dir);
        File.WriteAllText(closed,receipt+File.ReadAllText(proof));
        Refuse(()=>menu.InspectReturn(efi,dir));
        File.WriteAllText(proof,MigrationKit.Hash(File.ReadAllBytes(closed))+"\n");
        menu.InspectReturn(efi,dir);
        menu.WindowsFirst(nv,esp,sector);
        Check(nv.Read("BootOrder").SequenceEqual(new byte[]{1,0,2,0}));
    }
    static void Protected(string root) {
        var ident=Guid.NewGuid();
        var pc=new Inventory {WindowsSku=101,SecureBoot="On", HibernationEnabled=true,ActiveTpm2=true,
            HasTpmProtector=true,UsesXts=true,HasRecoveryPassword=true,Encryption="BitLocker protected",RecoveryIds=new[]{ident}};
        Check(NativeProfile.PairingId(pc)==ident && NativeProfile.Supports(pc,true,ident));
        Check(!NativeProfile.Supports(pc,true) && !NativeProfile.Supports(pc,true,Guid.NewGuid()));
        pc.RecoveryIds=new[]{ident,Guid.NewGuid()};
        Check(!NativeProfile.Supports(pc,true,ident) && NativeProfile.PairingId(pc)==Guid.Empty);
        pc.HasExternalKey=true;
        Check(NativeProfile.Supports(pc,true));
        pc.ActiveTpm2=false;
        Check(!NativeProfile.Supports(pc,true));
        string blob=Path.Combine(root,"startup.cred");
        ProtectedSetup.CheckSeal(root,root,false,false);
        File.WriteAllText(blob,"sample");
        Refuse(()=>ProtectedSetup.CheckSeal(root,root,false,true));
        ProtectedSetup.CheckSeal(root,root,true,true);
        ProtectedSetup.CheckSeal(root,root,false,false);
        File.WriteAllText(blob,"changed");
        Refuse(()=>ProtectedSetup.CheckSeal(root,root,true,true));
        File.Delete(blob);
        Refuse(()=>ProtectedSetup.CheckSeal(root,root,false,false));
    }
    static void MenuTest(string root) {
        Guid host=Guid.NewGuid(),esp=Guid.NewGuid();
        string digest=new string('a',64);
        var bytes=Encoding.ASCII.GetBytes("unsplit-native-1\n"+Guid.NewGuid().ToString("D")+
            "\n6.12.1-test\nTest Linux\n16\n"+String.Concat(Enumerable.Repeat(digest+"\n",4)));
        var image=new NativeImage(bytes);
        var files=new[]{"direct.efi","menu.efi","manager.efi","shim.efi","owner.der"}.ToDictionary(x=>x,x=>Encoding.ASCII.GetBytes(x));
        files.Add("manifest",bytes);
        string request=NativeProfile.Request(image,host,esp,false,true);
        files.Add("pair",Encoding.ASCII.GetBytes(request));
        var profile=new NativeProfile(files);
        Lifecycle(profile,root);
        var pc=new Inventory {OS=0,Admin=true,Windows11=true,SupportedDisk=true,Volume="C:",
            Healthy=false,Free=0,HibernationEnabled=true,Sector=4096};
        pc.Parts.Add(new Inventory.Part {Id=host,Type=Inventory.Data});
        pc.Parts.Add(new Inventory.Part {Id=esp,Type=Inventory.Esp,SystemPartition=true,Number=3});
        Refuse(()=>NativeImage.CheckStorage(pc));
        Check(profile.RecoveryLayout(pc)==pc.Parts[1]);
        pc.Parts[0].Id=Guid.NewGuid();
        Refuse(()=>profile.RecoveryLayout(pc));
        pc.Parts[0].Id=host;
        pc.Parts[1].Id=Guid.NewGuid();
        Refuse(()=>profile.RecoveryLayout(pc));
        Refuse(()=>NativeProfile.Request(image,host,esp,true,true));
        Refuse(()=>NativeProfile.Request(image,host,esp,false,false,Guid.NewGuid()));
        files["pair"]=Encoding.ASCII.GetBytes(request.Replace("menu","unsupported"));
        Refuse(()=>new NativeProfile(files));
        files["pair"]=Encoding.ASCII.GetBytes(request.Replace(MigrationKit.Hash(bytes),digest));
        Refuse(()=>new NativeProfile(files));
    }
    static void Main(string[] args) {
        var root=Directory.CreateDirectory(Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N"))).FullName;
        try { MenuTest(root);Protected(root); }
        finally {Directory.Delete(root,true);}
        Check(NativeSetup.PowerAware && !NativeSetup.PowerMatches(null));
        Check(NativeSetup.PowerMatches(NativeSetup.RestartOnly) && !NativeSetup.PowerMatches(!NativeSetup.RestartOnly));
        Check(!BootProfile.ValidDigest(null) && !BootProfile.ValidDigest(new string('a',64)+"\n"));
        var data=Pack("menu.efi","pair");
        var digest=MigrationKit.Hash(data);
        Check(BootProfile.Decode(new MemoryStream(data),digest)["pair"].Single()==42);
        Reject(data,new string('0',64));
        Reject(data,digest,true);
        Reject(Pack());
        Reject(Pack("z","a"));
        Reject(Pack("pair","pair"));
        Reject(Pack("../path"));
        Reject(Pack("a..b"));
        Reject(Pack("a/b"));
        Reject(data.Concat(new byte[]{0}).ToArray());
        Reject(data.Take(data.Length-1).ToArray());
        data[data.Length-2]=127;
        Reject(data);
        Check(args.Length%3==0);
        for(int i=0;i<args.Length;i+=3) {
            using(var input=File.OpenRead(args[i])) {
                var profile=new BootProfile(input,args[i+1]);
                if(profile.Native==null)Check(BootProfile.ValidDigest(profile.PairedToken));
                else Check(profile.PairedToken==null);
                Check(profile.Permanent==(args[i+2]=="menu" || args[i+2]=="recurring") && profile.Encrypted==(args[i+2]=="protected" || args[i+2]=="recovery"));
                if(profile.Native!=null)Check((profile.Native.RecoveryId!=Guid.Empty)==(args[i+2]=="recovery"));
                if(args[i+2]=="recurring") {
                    var folder=Directory.CreateDirectory(Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N"))).FullName;
                    try {Lifecycle(profile.Native,folder);}
                    finally {Directory.Delete(folder,true);}
                }
                Check(BootProfile.ValidDigest(profile.Fingerprint));
                Console.WriteLine("PASS "+profile.Title+" profile import checks");
            }
        }
        Console.WriteLine("PASS boot profile integrity, framing and power changes");
    }
}
