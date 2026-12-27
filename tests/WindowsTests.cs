// Exercise public planner logic without accessing host volumes, firmware or the network.
using System;
using System.IO;
using System.Linq;
using System.Threading;

sealed class WindowsTests : IProgress<int>
{
    static void Require(bool ok) { if (!ok) throw new Exception("Unexpected result"); }
    static void Reject<T>(Action fn) where T: Exception {
        try { fn(); } catch (T) { return; }
        throw new Exception("Accepted invalid data, expected " + typeof(T).Name);
    }

    public void Report(int value) { Require(value >= -1 && value <= 100); }
    static void Put(byte[] header, int field, uint value) {
        BitConverter.GetBytes(value).CopyTo(header, 1024 + field);
    }
    static void Seal(byte[] h) {
        uint crc = ~0u;
        for (int i=1024; i<2044; i++) {
            crc ^= h[i];
            for (int j=0; j<8; j++) crc = (crc & 1) == 0 ? crc >> 1 : (crc >> 1) ^ 0x82f63b78;
        }
        Put(h, 0x3fc, crc);
    }

    static void Storage(string root) {
        var pc = Inventory.Sample();
        pc.Validate();
        var linux = pc.Parts.Last();
        var g = LinuxUsage.GiB;
        Require(pc.Example && !pc.Checks().Any() && pc.Layout(linux).Contains("recovery"));
        var order = Inventory.Sample();
        var a = new Inventory.Part {Type=Inventory.Linux, Start=g/2+1048576, Size=g/4, Number=9};
        order.Parts.Insert(1,a);
        order.OS=2;
        var b = order.Parts[3];
        b.Type=Inventory.Linux;
        b.Number=8;
        var c = order.Parts[4];
        c.Number=4;
        order.Validate();
        Require(order.Layout(a).Contains("before Windows"));
        Require(order.Layout(b).Contains("directly follows"));
        Require(order.Layout(c).Contains("all 2 contiguous"));
        b.Type=Inventory.Data;
        Require(order.Layout(c).Contains("blocks expansion"));
        b.Type=Inventory.Recovery;
        Require(order.Layout(c).Contains("recovery partition"));
        c.Start+=512;
        Require(order.Layout(c).Contains("gap"));
        c.Start-=512;
        b.SystemPartition=true;
        Require(order.Layout(c).Contains("system partition"));
        Require(order.Layout(linux).Contains("Unsupported"));
        Require(linux.Usage.Estimate == 96*g);
        Require(Inventory.Fit(90*g-1, 96*g).Contains("7 GiB"));
        Require(Inventory.Fit(96*g, 96*g).Contains("Fits"));
        Require(Inventory.Fit(-1,96*g).Contains("unknown"));
        pc.SecureBoot = "Unknown"; pc.Healthy = false; pc.HibernationEnabled = true;
        pc.Encryption = "Encrypted"; pc.EfiFree = 10;
        Require(pc.Checks().Count() == 5);
        linux.Start = 2*g;
        Reject<InvalidDataException>(pc.Validate);
        linux.Start = 460*g;
        Reject<InvalidDataException>(pc.Validate);
        var h = new byte[4096];
        Put(h,0x38,0x1ef53); Put(h,0x5c,4); Put(h,0x60,0x22c2); Put(h,0x64,0x400);
        h[1024 + 0x175] = 1;
        Put(h,0,1024); Put(h,16,900); Put(h,4,32768); Put(h,12,16384);
        Put(h,0x18,2); Put(h,0x1c,2); Seal(h);
        var used = LinuxUsage.Parse(h,g);
        Require(used.Used == 64L<<20 && used.Inodes == 124 && used.Available==64L<<20);
        Put(h,8,1024); Seal(h);
        Require(LinuxUsage.Parse(h,g).Available==60L<<20);
        Put(h,8,18000); Seal(h);
        Require(LinuxUsage.Parse(h,g).Available==0);
        Put(h,8,0); Seal(h);
        Reject<InvalidDataException>(() => LinuxUsage.Parse(h,4096));
        foreach (var pos in new[]{ 0x38, 0x175, 0x3fc, 0x18, 0x64, 0x60, 0x158, 0xe8 }) {
            var bad = (byte[])h.Clone(); bad[1024 + pos] ^= 4;
            if (pos != 0x3fc && pos != 0x64) Seal(bad);
            Reject<InvalidDataException>(() => LinuxUsage.Parse(bad,g));
        }
        var dir = Directory.CreateDirectory(Path.Combine(root,"Unsplit-"+new string('a',64))).FullName;
        var image = Path.Combine(dir,"mint.ext4");
        using (var file = File.Create(image)) { file.Write(h,0,h.Length); file.SetLength(128L<<20); }
        var paths = new System.Collections.Generic.List<string>();
        Require(Inventory.FindImages(root,paths).Single().Contains("available to Mint") && paths.Single() == image);
        string backup = Path.Combine(dir,"backup.ext4");
        using (var source = MintMedia.OpenImage(image))
            MintMedia.CopyImage(source,backup,CancellationToken.None,new WindowsTests()).GetAwaiter().GetResult();
        using (var copy = File.OpenRead(backup))
            Require(copy.Length == 128L<<20 && LinuxUsage.Image(copy).Inodes == 124);
        using (var source = MintMedia.OpenImage(image))
            Reject<IOException>(() => MintMedia.CopyImage(source,backup,CancellationToken.None,new WindowsTests()).GetAwaiter().GetResult());
        File.WriteAllText(Path.Combine(dir,"active09"),"active");
        paths.Clear();
        Require(Inventory.FindImages(root,paths).Single().Contains("Unclosed") && paths.Count == 0);
        Reject<InvalidDataException>(() => MintMedia.OpenImage(image));
        Require(File.Exists(Path.Combine(dir,"active09")));
        Console.WriteLine("PASS partition checks, space, ext4 refusals, image and session marker");
    }

    static void Media(string root) {
        var observer = new WindowsTests();
        string path = Path.Combine(root,"media.iso");
        const string digest = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
        Action<string, CancellationToken> test = (s,c) => {
            using (var input = new MemoryStream(System.Text.Encoding.ASCII.GetBytes(s)))
                MintMedia.Receive(input,path,3,digest,c,observer).GetAwaiter().GetResult();
        };
        var token = CancellationToken.None;
        Reject<OperationCanceledException>(() => test("abc", new CancellationToken(true)));
        foreach (string s in new[] { "", "ab", "abd", "abcd" })
            Reject<InvalidDataException>(() => test(s,token));
        Require(!Directory.EnumerateFiles(root).Any());
        test("abc",token);
        Reject<IOException>(() => test("bad",token));
        Require(File.ReadAllText(path) == "abc" && Directory.EnumerateFiles(root).Count() == 1);
        Console.WriteLine("PASS verified media, truncation, oversize, corruption, cancellation and no overwrite");
    }

    public static void Main(string[] args) {
        if (args.Length == 2 && args[0] == "--iso") {
            MintMedia.Check(args[1], CancellationToken.None, new WindowsTests());
            Console.WriteLine("PASS real Mint 22.3 ISO");
            return;
        }
        if (args.Length == 2 && args[0] == "--ext4") {
            using (var file = File.OpenRead(args[1])) {
                var data = LinuxUsage.Image(file);
                Console.WriteLine("{0} {1}",data.Used,data.Inodes);
            }
            return;
        }
        var root = Directory.CreateDirectory(Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N")));
        try { Storage(root.FullName); Media(root.FullName); }
        finally { root.Delete(true); }
    }
}
