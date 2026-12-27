// Private qualification tool. Compile with Firmware.cs and Storage.cs, never embed
// it in the public installer. The caller verifies geometry, Windows and image health.
using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.RegularExpressions;

public static class IsoTrial {
    static string Hash(string path) {
        using (var src=File.OpenRead(path))
        using (var sha=SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(src)).Replace("-","").ToLowerInvariant();
    }

    public static int Main(string[] args) {
        try {
            if (args.Length!=7) throw new ArgumentException("stage, verify or retire, ESP drive, ESP GUID, offset, size, UKI hash, source or slot");
            if (!Regex.IsMatch(args[1],@"^[D-Z]:$") || !Regex.IsMatch(args[5],@"^[a-f0-9]{64}$"))
                throw new ArgumentException("Bad drive or hash");
            string name="iso-"+args[5].Substring(0,16)+".efi";
            string file=@"\EFI\Unsplit\"+name;
            string dest=args[1]+file;
            var nv=new WindowsUefi();
            var boot=new BootEntry(nv,BootEntry.EncodePath(new Guid(args[2]),long.Parse(args[3]),
                        long.Parse(args[4]),"Unsplit ISO trial",file));
            var order=nv.Read("BootOrder");
            if (order==null || order.Length<4 || order.Length%2!=0 || nv.Read("BootNext")!=null)
                throw new IOException("Inspect pending firmware action before continuing.");
            if (!File.Exists(args[1]+@"\EFI\Microsoft\Boot\bootmgfw.efi") ||
                    !File.Exists(args[1]+@"\EFI\Unsplit\unsplitx64.efi"))
                throw new IOException("Missing fallback.");
            if (args[0]=="stage" || args[0]=="verify") {
                if (File.Exists(dest) || Hash(args[6])!=args[5])
                    throw new IOException("Duplicate or unverified loader");
                // Operator evidence, never a substitute for independently verifying the UKI.
                if (File.ReadAllText(args[6]+".nested")!="UNSPLIT-NESTED-1 "+args[5]+"\n")
                    throw new IOException("Run the nested filesystem shutdown test for this exact loader first.");
                ushort slot=boot.Allocate();
                Console.WriteLine("Slot="+slot);
                if (args[0]=="verify") return 0;
                using (var src=File.OpenRead(args[6]))
                using (var f=new FileStream(dest,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                    src.CopyTo(f); f.Flush(true);
                }
                if (Hash(dest)!=args[5]) throw new IOException("ESP readback failed");
                boot.Queue(slot);
                if (!boot.Matches(slot) || !BitConverter.GetBytes(slot).SequenceEqual(nv.Read("BootNext")))
                    throw new IOException("BootNext readback failed");
            } else if (args[0]=="retire") {
                ushort slot=ushort.Parse(args[6]);
                if (slot<256 || slot>=512 || Enumerable.Range(0,order.Length/2).Any(i=>BitConverter.ToUInt16(order,i*2)==slot)
                        || Hash(dest)!=args[5]) throw new IOException("Refusing changed or permanent entry");
                boot.Remove(slot);
                File.Delete(dest);
            } else throw new ArgumentException("Unknown action");
            if (!nv.Read("BootOrder").SequenceEqual(order)) throw new IOException("Boot order changed");
            return 0;
        } catch (Exception exc) {
            Console.Error.WriteLine(exc.Message);
            return 1;
        }
    }
}
