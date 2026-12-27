// The installed app interprets a small set of data records. It never loads
// assemblies, scripts or programmer-supplied file paths from a boot package.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

sealed class BootProfile {
    const string Home=@"C:\UnsplitBootProfiles";
    const string Shim="e103c5d02657879f141b086ed703584d28bb9e2721b423333be085ee1b4d397b";
    const string Manager="30ea13138310f0819c1d875fcf3a6cdce8a1607cfd7578053a2df894a41630ae";
    static readonly string[] Common={"pair","owner.der","shim.efi","manager.efi","menu.efi","direct.efi"};
    static readonly string[] Drivers={"nvidia.ko","nvidia-drm.ko","nvidia-modeset.ko","nvidia-peermem.ko","nvidia-uvm.ko"};
    static readonly string[] Menu={"retired","closed.dat","menu.env","last.env"};
    internal readonly string Digest,Build,PairedToken;
    internal readonly bool Permanent,Encrypted;
    internal readonly NativeProfile Native;
    readonly Dictionary<string,byte[]> files;
    // The original kit programs read pinned embedded resources. In the app
    // the scope lasts for one operation on the elevated STA thread only.
    [ThreadStatic] static BootProfile current;
    internal static bool Has(string key) { return current.files.ContainsKey(key); }
    internal static byte[] Resource(string key) { return current.files[key]; }
    internal static bool ValidDigest(string value) {
        return value!=null && Regex.IsMatch(value,@"\A[0-9a-f]{64}\z");
    }
    static void Need(bool ok) { NativeImage.Check(ok,"Unrecognized or incomplete signed boot profile."); }
    static byte[] Take(BinaryReader input,int count) {
        Need(count>0 && count<=input.BaseStream.Length-input.BaseStream.Position);
        var result=input.ReadBytes(count);
        Need(result.Length==count);
        return result;
    }
    static int Limit(string name) {
        if(name=="shim.efi" || name=="manager.efi")return 4<<20;
        if(name=="direct.efi")return 200<<20;
        if(name=="menu.efi" || Drivers.Contains(name))return 32<<20;
        return 4096;
    }
    internal static Dictionary<string,byte[]> Decode(Stream input,string expected) {
        Need(ValidDigest(expected) && input.CanSeek && input.Position==0 && input.Length<=256L<<20);
        NativeImage.Check(NativeImage.Sha(input)==expected,"Profile checksum mismatch. Nothing was installed.");
        input.Position=0;
        var result=new Dictionary<string,byte[]>(StringComparer.Ordinal);
        using(var r=new BinaryReader(input,Encoding.ASCII,true)) {
            byte[] header=Encoding.ASCII.GetBytes("Unsplit-Boot-1\n");
            Need(Take(r,header.Length).SequenceEqual(header));
            int count=r.ReadByte();
            Need(count>0 && count<=24);
            string previous="";
            for(int i=0;i<count;i++) {
                var name=Encoding.ASCII.GetString(Take(r,r.ReadByte()));
                Need(Regex.IsMatch(name,@"\A[a-z][a-z0-9.-]{0,30}\z") &&
                    !name.Contains("..") && String.CompareOrdinal(previous,name)<0);
                int size=r.ReadInt32();
                Need(size>0 && size<=Limit(name));
                result.Add(name,Take(r,size));
                previous=name;
            }
            Need(input.Position==input.Length);
        }
        return result;
    }
    internal BootProfile(Stream input,string expected) {
        Digest=expected;
        files=Decode(input,expected);
        Need(Common.All(files.ContainsKey) && MigrationKit.Hash(files["shim.efi"])==Shim &&
            MigrationKit.Hash(files["manager.efi"])==Manager);
        OwnerRequest.CheckCertificate(files["owner.der"]);
        string[] fields=Encoding.ASCII.GetString(files["pair"]).Split('\n');
        if(fields[0]=="Native-Switch-1") {
            Need(new HashSet<string>(Common.Concat(new[]{"manifest"})).SetEquals(files.Keys));
            Native=new NativeProfile(files);
            Build=Native.Image.Token;
            Encrypted=Native.Encrypted;
            Permanent=Native.Recurring;
            return;
        }
        Need(fields.Length==9);
        PairedToken=fields[4];
        Build=fields[6];
        Permanent=fields[0]=="Mint-Menu-1";
        Encrypted=fields[0]=="Mint-BitLocker-1" || fields[0].StartsWith("Mint-Recovery-1:",StringComparison.Ordinal);
        var names=new HashSet<string>(Common);
        names.UnionWith(Drivers);
        names.UnionWith(new[]{"layout","driver-sums"});
        if(Permanent)names.UnionWith(Menu);
        else {
            names.Add("reviewed");
            if(Encrypted && files.ContainsKey("stage-from"))names.Add("stage-from");
        }
        Need(names.SetEquals(files.Keys));
        Need(ValidDigest(Encoding.ASCII.GetString(files["layout"])));
        Use(null);
    }
    internal string Title {
        get { return Native!=null?Native.Image.Title+(Permanent?" • signed menu":Encrypted?" • TPM":" • signed switch"):
            Permanent?"Mint • recurring menu":Encrypted?"Mint • encrypted Windows":"Mint • signed session"; }
    }
    internal void Use(string action) {
        Need(current==null);
        current=this;
        try {
            if(Native!=null)Native.Run(action);
            else if(Permanent) {
                var menu=new MintMenu();
                if(action!=null)menu.Run(action);
            } else {
                var session=new MintSession();
                if(action!=null)session.Run(action);
            }
        } finally { current=null; }
    }

    internal static IEnumerable<string> Registered() {
        if(!MigrationKit.Exists(Home))yield break;
        NativeSetup.Owned(Home);
        foreach(var file in Directory.EnumerateFiles(Home,"*.usboot")) {
            var digest=Path.GetFileNameWithoutExtension(file);
            if(ValidDigest(digest))yield return digest;
        }
    }
    internal static BootProfile Load(string digest) {
        Need(ValidDigest(digest));
        NativeSetup.Owned(Home);
        string path=Path.Combine(Home,digest+".usboot");
        Need(MigrationKit.Exists(path));
        using(var input=File.OpenRead(path))return new BootProfile(input,digest);
    }
    // The digest must come from the administrator on the local desktop. Do
    // not trust a neighboring file or parameters sent by a regular account.
    internal static BootProfile Import(string path,string digest,string pairedToken=null) {
        Need(ValidDigest(digest) && path.StartsWith(@"C:\",StringComparison.OrdinalIgnoreCase) &&
            path.IndexOf(':',2)<0 && path.EndsWith(".usboot",StringComparison.OrdinalIgnoreCase) &&
            MigrationKit.Exists(path));
        using(var file=File.OpenRead(path)) {
            var profile=new BootProfile(file,digest);
            NativeImage.Check(pairedToken==null || profile.PairedToken==pairedToken,
                "This startup profile belongs to a different installation.");
            profile.CheckMachine();
            if(!ProfilePrompt.Approve(profile))throw new OperationCanceledException();
            if(!MigrationKit.Exists(Home))NativeSetup.PrivateDir(Home,false);
            NativeSetup.Owned(Home);
            var dest=Path.Combine(Home,digest+".usboot");
            if(!MigrationKit.Exists(dest)) {
                var temp=Path.Combine(Home,Guid.NewGuid().ToString("N")+".part");
                try {
                    file.Position=0;
                    using(var copy=new FileStream(temp,FileMode.CreateNew,FileAccess.ReadWrite,FileShare.None)) {
                        file.CopyTo(copy);
                        copy.Flush(true);
                        copy.Position=0;
                        Need(NativeImage.Sha(copy)==digest);
                    }
                    File.Move(temp,dest);
                } finally { if(File.Exists(temp))File.Delete(temp); }
            }
            return Load(digest);
        }
    }
    void CheckMachine() {
        if(Native!=null) { Native.Run("status");return; }
        MintBootFiles.RequireAsus();
        var pc=Inventory.Scan();
        NativeImage.CheckStorage(pc);
        WindowsUefi.RequireSecureBoot(new WindowsUefi());
        current=this;
        try {
            var info=Encoding.ASCII.GetString(files["pair"]);
            MintBootFiles target=Permanent?(MintBootFiles)new MintMenu():new MintSlot(info,Resource("shim.efi"),
                Resource("menu.efi"),Resource("direct.efi"),Resource("manager.efi"));
            target.CheckDisk(pc,Encoding.ASCII.GetString(files["layout"]));
        } finally {current=null;}
    }
    internal string Fingerprint {get {return MigrationKit.Hash(files["owner.der"]);}}
}
