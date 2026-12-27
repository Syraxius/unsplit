// Native install. No ISO, VM or WSL code runs in the elevated
// process. The only inputs across UAC are bounded data and a reviewed digest.
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

sealed class NativeImage {
    internal const long GiB=1L<<30;
    internal readonly string Id, Release, Title, Iso, Kernel, Ramdisk, Hash;
    internal readonly long Size;
    internal readonly byte[] Manifest;
    internal string Token {get {return Id.Replace("-","");}}
    internal string Folder {get {return @"C:\UnsplitOS-"+Token;}}
    internal static void Check(bool yes,string message) {
        if (!yes) throw new InvalidDataException(message);
    }
    internal NativeImage(byte[] data) {
        Check(data.Length<=1024 && data.All(b=>b==10 || b>=32 && b<127),"Invalid Linux image description.");
        var lines=Encoding.ASCII.GetString(data).Split('\n');
        Guid id;
        int size;
        Check(lines.Length==10 && lines[0]=="unsplit-native-1" && lines[9]=="","Unexpected Linux image format.");
        Check(Guid.TryParseExact(lines[1],"D",out id) && id!=Guid.Empty && id.ToString("D")==lines[1],"Invalid filesystem ID.");
        Check(Regex.IsMatch(lines[2],@"\A[0-9][A-Za-z0-9._+-]{2,95}\z") &&
              Regex.IsMatch(lines[3],@"\A[A-Za-z0-9][ A-Za-z0-9._()+-]{0,55}\z"),"Invalid release or distribution name.");
        Check(int.TryParse(lines[4],out size) && size>=16 && size<=128 && size.ToString()==lines[4],"Invalid disk size.");
        Check(lines.Skip(5).Take(4).All(s=>Regex.IsMatch(s,@"\A[a-f0-9]{64}\z")),"Missing integrity check.");
        Id=lines[1]; Release=lines[2]; Title=lines[3]; Size=size*GiB; Iso=lines[5];
        Kernel=lines[6]; Ramdisk=lines[7]; Hash=lines[8]; Manifest=data;
    }
    internal static NativeImage Read(string dir) {
        string file=Path.Combine(dir,"manifest");
        Check(MigrationKit.Exists(dir) && MigrationKit.Exists(file) && new FileInfo(file).Length<=1024,"Missing native installation.");
        return new NativeImage(File.ReadAllBytes(file));
    }
    internal byte[] Settings(Guid part) {
        Check(part!=Guid.Empty,"Missing Windows partition identity.");
        string data="# GRUB Environment Block\nus_title="+Title+"\nus_part="+part.ToString("D")+"\n";
        return Encoding.ASCII.GetBytes(data.PadRight(1024,'#'));
    }
    internal byte[] Checksums(string slot) {
        Check(Regex.IsMatch(slot,@"\Aos(0[1-9]|1[0-6])\z"),"Invalid operating system slot.");
        string prefix="  /EFI/"+NativeSetup.MenuDirectory+"/"+slot+"/";
        return Encoding.ASCII.GetBytes(Kernel+prefix+"kernel\n"+Ramdisk+prefix+"ramdisk\n");
    }
    internal static long Ceiling(long partitionBytes) {
        Check(partitionBytes>=43*GiB,"The Windows partition is too small.");
        return Math.Min(1024,partitionBytes/GiB-42)*GiB;
    }
    internal void CheckRoot(string path,long ceiling=0) {
        Check(MigrationKit.Exists(path),"Missing Linux image.");
        long actual=new FileInfo(path).Length;
        Check(actual==Size || (actual>Size && actual<=ceiling && actual%GiB==0),"Wrong Linux image size.");
        using(var f=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read)) {
            Check(LinuxUsage.Image(f).Capacity==actual,"Unexpected ext4 size.");
            var uuid=new byte[16];
            f.Position=1024+104;
            Check(f.Read(uuid,0,16)==16 && BitConverter.ToString(uuid).Replace("-","").ToLowerInvariant()==Token,
                "The ext4 filesystem does not match this installation.");
        }
    }
    internal static string Sha(Stream f) {
        using(var sha=SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(f)).Replace("-","").ToLowerInvariant();
    }
    internal static long SizeOf(string path,long max) {
        Check(MigrationKit.Exists(path),"Missing boot component.");
        var f=new FileInfo(path);
        Check((f.Attributes & (FileAttributes.Directory|FileAttributes.ReparsePoint|FileAttributes.Encrypted|FileAttributes.Compressed))==0 &&
              f.Length>=1048576 && f.Length<=max,"Unsupported file type or length.");
        return f.Length;
    }
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool DeviceIoControl(Microsoft.Win32.SafeHandles.SafeFileHandle handle,uint code,
        IntPtr input,uint inputBytes,IntPtr output,uint outputBytes,out uint returned,IntPtr overlapped);

    // A seek in a marked NTFS sparse file leaves an actual hole. Writing a
    // stream of zero bytes would still allocate space for the empty blocks.
    internal static void SparseCopy(Stream input,Stream output,long length) {
        var block=new byte[65536];
        long remaining=length;
        while(remaining>0) {
            int count=input.Read(block,0,(int)Math.Min(remaining,block.Length));
            Check(count>0,"Short Linux image.");
            int i=0;
            while(i<count && block[i]==0)i++;
            if(i==count) output.Seek(count,SeekOrigin.Current);
            else output.Write(block,0,count);
            remaining-=count;
        }
        output.SetLength(length);
    }
    internal static void Copy(string source,string dest,string expected,long size,bool sparse=false) {
        using(var file=new FileStream(source,FileMode.Open,FileAccess.Read,FileShare.Read,1048576,FileOptions.SequentialScan)) {
            Check(file.Length==size,"Source changed. Start again.");
            using(var output=new FileStream(dest,FileMode.CreateNew,FileAccess.Write,FileShare.None,1048576)) {
                if(sparse) {
                    const uint SetSparse=0x900c4;
                    uint returned;
                    Check(DeviceIoControl(output.SafeFileHandle,SetSparse,IntPtr.Zero,0,IntPtr.Zero,0,out returned,IntPtr.Zero),
                          "Windows could not enable sparse storage on C:.");
                    SparseCopy(file,output,size);
                } else file.CopyTo(output,1048576);
                output.Flush(true);
            }
        }
        using(var saved=File.OpenRead(dest))
            Check(saved.Length==size && Sha(saved)==expected,"Readback failed. No boot was scheduled.");
    }
    internal static byte[] Pair(byte[] template,Guid esp) {
        string marker=Guid.Empty.ToString("D");
        var text=Encoding.ASCII.GetString(template);
        int index=text.IndexOf(marker,StringComparison.Ordinal);
        Check(esp!=Guid.Empty && index>=0 && index==text.LastIndexOf(marker,StringComparison.Ordinal),"Invalid boot template.");
        var data=(byte[])template.Clone();
        Encoding.ASCII.GetBytes(esp.ToString("D")).CopyTo(data,index);
        return data;
    }
    internal static void CheckLayout(Inventory pc) {
        Check(pc.Admin && !pc.Example && pc.Windows11 && pc.Volume=="C:" && pc.SupportedDisk &&
              pc.OS>=0 && pc.OS<pc.Parts.Count && pc.Parts[pc.OS].Type==Inventory.Data && pc.Parts[pc.OS].Id!=Guid.Empty &&
              pc.Parts.Count(p=>p.Type==Inventory.Esp && p.SystemPartition)==1,
              "Requires Windows 11, GPT and the system EFI partition on the Windows disk.");
    }
    internal static void CheckStorage(Inventory pc) {
        CheckLayout(pc);
        Check(pc.FileSystem=="NTFS" && pc.Healthy && pc.Free>=42*GiB,"Check NTFS health and the 42 GiB reserve.");
    }
    internal static void Preflight(Inventory pc) {
        CheckStorage(pc);
        Check(pc.Encryption=="Decrypted",pc.NativeEncryptionMessage());
        Check(pc.SecureBoot=="Off","This installation requires Secure Boot to be off.");
        if(NativeSetup.RestartOnly) {
            Check(pc.HibernationEnabled.HasValue,"Windows could not confirm its power settings.");
        } else Check(pc.HibernateOff && !MigrationKit.Exists(@"C:\hiberfil.sys"),"Windows hibernation and Fast Startup must already be off.");
    }
}

// Exactly the four scalar fields read by the embedded GRUB program.
sealed class MenuSettings {
    internal static readonly string[] Delays={"3","5","10","30","-1"};
    internal bool Remember=true;
    internal string Default="windows", Last="windows", Delay="5";
    internal void Forget(string slot) {
        if(Default==slot)Default="windows";
        if(Last==slot)Last="windows";
    }
    static bool Valid(string slot) {return Regex.IsMatch(slot,@"\A(windows|0[1-9]|1[0-6])\z");}
    internal byte[] Encode() {
        NativeImage.Check(Valid(Default) && Valid(Last) && Delays.Contains(Delay),"Invalid startup settings.");
        return Encoding.ASCII.GetBytes(("# GRUB Environment Block\nus_mode="+(Remember?"remember":"fixed")+
            "\nus_default="+Default+"\nus_last="+Last+"\nus_delay="+Delay+"\n").PadRight(1024,'#'));
    }
    internal static MenuSettings Decode(byte[] bytes) {
        NativeImage.Check(bytes.Length==1024,"Invalid startup settings size.");
        string[] lines=Encoding.ASCII.GetString(bytes).Split('\n');
        NativeImage.Check(lines.Length==6,"Unexpected startup settings.");
        var fields=new System.Collections.Generic.Dictionary<string,string>();
        foreach(var line in lines.Skip(1).Take(4)) {
            var pair=line.Split('=');
            NativeImage.Check(pair.Length==2 && !fields.ContainsKey(pair[0]),"Unexpected startup field.");
            fields.Add(pair[0],pair[1]);
        }
        NativeImage.Check(lines[0]=="# GRUB Environment Block" && lines[5].All(c=>c=='#') &&
            new[]{"us_mode","us_default","us_last","us_delay"}.All(fields.ContainsKey) &&
            (fields["us_mode"]=="remember" || fields["us_mode"]=="fixed"),"Check startup settings.");
        var result=new MenuSettings {Remember=fields["us_mode"]=="remember", Default=fields["us_default"],
            Last=fields["us_last"],Delay=fields["us_delay"]};
        result.Encode();
        return result;
    }
    internal static MenuSettings Read(string dir) {
        var path=Path.Combine(dir,"menu.env");
        if(!MigrationKit.Exists(path))return new MenuSettings();
        NativeImage.Check(new FileInfo(path).Length==1024,"Unexpected menu configuration.");
        return Decode(File.ReadAllBytes(path));
    }
    internal void Save(string dir) {
        var path=Path.Combine(dir,"menu.env");
        byte[] bytes=Encode();
        if(!MigrationKit.Exists(path)) {MigrationKit.Create(path,bytes);return;}
        var old=Read(dir);
        if(bytes.SequenceEqual(old.Encode()))return;
        // Update the preallocated GRUB environment block, never the loader.
        using(var file=new FileStream(path,FileMode.Open,FileAccess.ReadWrite,FileShare.None)) {
            NativeImage.Check(file.Length==bytes.Length,"Startup settings changed.");
            var current=new byte[bytes.Length];
            NativeImage.Check(file.Read(current,0,current.Length)==current.Length &&
                Decode(current).Encode().SequenceEqual(old.Encode()),"Startup settings changed.");
            file.Position=0;
            file.Write(bytes,0,bytes.Length);
            file.Flush(true);
        }
        NativeImage.Check(File.ReadAllBytes(path).SequenceEqual(bytes),"Could not verify startup settings.");
    }
}


static class NativeSetup {
    // Freeze the UI's choice for the lifetime of each process. The elevated
    // operation independently checks the live inventory before every write.
#if POWER_AWARE
    static readonly bool restartMode=ReadPower();
    static bool ReadPower() {
        if(Environment.OSVersion.Platform!=PlatformID.Win32NT)return false;
        try {
            return Equals(Microsoft.Win32.Registry.GetValue(
                @"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\Power","HibernateEnabled",null),1);
        } catch(UnauthorizedAccessException) {return false;}
          catch(System.Security.SecurityException) {return false;}
          catch(IOException) {return false;}
    }
#endif
    internal static string MenuDirectory {
        get {
#if POWER_AWARE
            if(RestartOnly)return "UnsplitRestart";
#endif
            return "UnsplitOS";
        }
    }
    internal static bool PowerAware {
        get {
#if POWER_AWARE
            return true;
#else
            return false;
#endif
        }
    }
    internal static string Converter {
        get {return PowerAware && RestartOnly?"iso-restart.py":"iso-copy.py";}
    }
    internal static bool PowerMatches(bool? enabled) {
        return !PowerAware || enabled==RestartOnly;
    }
    internal static string StageAction {
        get {
#if POWER_AWARE
            if(RestartOnly)return "--native-restart-stage";
#endif
            return "--native-stage";
        }
    }
    internal static bool RestartOnly {
        get {
#if RESTART_TRIAL
            return true;
#elif POWER_AWARE
            return restartMode;
#else
            return false;
#endif
        }
    }
    [StructLayout(LayoutKind.Sequential)]
    struct SecurityAttributes {
        public int Size;
        public IntPtr Descriptor;
        public int Inherit;
    }
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern bool CreateDirectory(string path,ref SecurityAttributes security);
    static readonly string[] Temporary={"console.log","verify.log","system.raw","manifest","kernel","ramdisk","initrd","vmlinuz"};
    internal static string Stage(string ticket) {
        NativeImage.Check(Regex.IsMatch(ticket,@"\A[a-f0-9]{32}\z"),"Bad request.");
        var path=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"UnsplitStage-"+ticket);
        NativeImage.Check(path.StartsWith(@"C:\",StringComparison.OrdinalIgnoreCase),"Requires local application data on C:.");
        return path;
    }
    internal static void PrivateDir(string path,bool user) {
        NativeImage.Check(!MigrationKit.Exists(path),"Destination already exists. Nothing replaced.");
        var acl=new DirectorySecurity();
        acl.SetAccessRuleProtection(true,false);
        var admins=new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid,null);
        var system=new SecurityIdentifier(WellKnownSidType.LocalSystemSid,null);
        using (var me=WindowsIdentity.GetCurrent()) {
            foreach(var sid in user?new[]{admins,system,me.User}:new[]{admins,system})
                acl.AddAccessRule(new FileSystemAccessRule(sid,FileSystemRights.FullControl,
                    InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit,PropagationFlags.None,AccessControlType.Allow));
        }
        // The managed helper also succeeds for existing directories. Require
        // exclusive creation with the final ACL in a single system call.
        if(!user) acl.SetOwner(admins);
        var pinned=GCHandle.Alloc(acl.GetSecurityDescriptorBinaryForm(),GCHandleType.Pinned);
        try {
            var attrs=new SecurityAttributes {
                Size=Marshal.SizeOf(typeof(SecurityAttributes)),Descriptor=pinned.AddrOfPinnedObject()
            };
            if(!CreateDirectory(path,ref attrs))
                throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        } finally { pinned.Free(); }
        NativeImage.Check(MigrationKit.Exists(path) && !Directory.EnumerateFileSystemEntries(path).Any() &&
            Directory.GetAccessControl(path).AreAccessRulesProtected,"Could not protect the new folder.");
    }
    internal static void CleanStage(string path) {
        if (!MigrationKit.Exists(path)) return;
        foreach (var name in Temporary) {
            string f=Path.Combine(path,name);
            if (MigrationKit.Exists(f)) File.Delete(f);
        }
        Directory.Delete(path,false);
    }
    internal static int Elevate(string arguments) {
        using(var proc=Process.Start(new ProcessStartInfo(Application.ExecutablePath,arguments) { UseShellExecute=true,Verb="runas" })) {
            proc.WaitForExit();
            return proc.ExitCode;
        }
    }
    static void Need(bool condition,string message) { NativeImage.Check(condition,message); }
    static byte[] Menu(Guid esp) {
        using(var input=Assembly.GetExecutingAssembly().GetManifestResourceStream(PowerAware && RestartOnly?"restart.efi":"native.efi"))
        using(var output=new MemoryStream()) {
            input.CopyTo(output);
            return NativeImage.Pair(output.ToArray(),esp);
        }
    }
    static void Match(string path,byte[] bytes) {
        Need(MigrationKit.Exists(path) && new FileInfo(path).Length==bytes.Length && File.ReadAllBytes(path).SequenceEqual(bytes),
             "Unrecognized EFI file. No boot change.");
    }
    internal static BootEntry Boot(Inventory pc,IUefi nv) {
        var esp=pc.Parts.Single(p=>p.Type==Inventory.Esp && p.SystemPartition);
        return new BootEntry(nv,BootEntry.EncodePath(esp.Id,esp.Start,esp.Size,"Unsplit Linux",
            @"\EFI\"+MenuDirectory+@"\menu.efi",checked((uint)esp.Number),pc.Sector));
    }
    enum MenuAction { Cancel, Apply, Install, Remove, Open }
    static MenuAction Choice(MenuSettings settings,string[] slots,string[] labels,bool installed) {
        using(var f=Brand.Window("Boot menu",542)) {
            Brand.Text(f,installed?"Unsplit is in your firmware’s boot order.":"Unsplit is outside the boot order. Install it from Advanced.",30,133,590,32,14,false,Brand.Muted);
            var p=Brand.Block(f,30,182,590,222,Brand.Page,true);
            var remember=new CheckBox {Text="Remember the last OS I used",Checked=settings.Remember,Font=Brand.Face(16,true),ForeColor=Brand.Ink};
            remember.SetBounds(20,14,545,42);p.Controls.Add(remember);
            Brand.Block(p,20,71,550,1,Brand.Rule);
            Func<int,string,string[],int,ComboBox> field=(y,title,items,index)=>{
                Brand.Text(p,title,20,y-6,146,40,15,true);
                var box=new ComboBox {DropDownStyle=ComboBoxStyle.DropDownList,Font=Brand.Face(15),AccessibleName=title,DropDownWidth=530};
                box.Items.AddRange(items);box.SelectedIndex=index;
                box.SetBounds(172,y,396,36);p.Controls.Add(box);
                return box;
            };
            var fallback=Math.Max(0,Array.IndexOf(slots,settings.Default));
            var last=Math.Max(0,Array.IndexOf(slots,settings.Last));
            var os=field(96,"Default OS",labels,fallback);
            // Keep the saved fixed default in the picker, even when switching
            // to the last selection. Display that selection as readable text.
            var lastOS=Brand.Text(p,labels[last],172,90,396,40,15,false,Brand.Muted);
            lastOS.AccessibleName="Last selection";
            lastOS.AutoEllipsis=true;
            Action updateDefault=delegate {
                os.Visible=!remember.Checked;
                lastOS.Visible=remember.Checked;
            };
            remember.CheckedChanged+=delegate{updateDefault();};
            updateDefault();
            var delay=field(158,"Countdown",MenuSettings.Delays.Select(x=>x=="-1"?"No countdown":x+" seconds").ToArray(),Array.IndexOf(MenuSettings.Delays,settings.Delay));
            Brand.Paragraph(f,"These settings also appear in the Unsplit startup menu.",30,422,590,14,Brand.Muted);
            MenuAction result=MenuAction.Cancel;
            Brand.Button(f,"Advanced",176,479,148,delegate{
                var choice=AdvancedMenu(installed);
                if(choice==MenuAction.Cancel)return;
                result=choice;f.DialogResult=DialogResult.OK;
            });
            Brand.Button(f,"Apply",450,479,170,delegate{
                settings.Remember=remember.Checked;
                settings.Default=slots[os.SelectedIndex];
                settings.Delay=MenuSettings.Delays[delay.SelectedIndex];
                result=MenuAction.Apply;f.DialogResult=DialogResult.OK;
            },Brand.Style.Primary);
            Brand.Dismiss(f,"Back");
            return f.ShowDialog()==DialogResult.OK?result:MenuAction.Cancel;
        }
    }
    static MenuAction AdvancedMenu(bool installed) {
        using(var f=Brand.Window("Advanced boot options",531)) {
            MenuAction result=MenuAction.Cancel;
            string action=installed?"Remove Unsplit boot loader":"Install Unsplit boot loader";
            Brand.Paragraph(f,installed?
                "Remove the startup menu from your firmware’s boot order. All operating systems and files stay on this PC. You can restore the menu here later.":
                "Choose an OS when you start this PC. Unsplit will move to the top of the boot order. If the menu doesn’t appear, select Unsplit Linux in your BIOS or UEFI settings.",30,142,590);
            Brand.Button(f,action,30,220,340,delegate{
                var choice=installed?MenuAction.Remove:MenuAction.Install;
                if(ConfirmChoice(choice)){result=choice;f.DialogResult=DialogResult.OK;}
            },installed?Brand.Style.Danger:Brand.Style.Normal);
            Brand.Block(f,30,286,590,1,Brand.Rule);
            Brand.Paragraph(f,"Show the menu once and wait for a choice. Your usual boot order will resume afterward.",30,312,590);
            Brand.Button(f,"Open Unsplit boot loader on next boot",30,378,340,delegate{
                if(ConfirmChoice(MenuAction.Open)){result=MenuAction.Open;f.DialogResult=DialogResult.OK;}
            });
            Brand.Dismiss(f,"Back");
            return f.ShowDialog()==DialogResult.OK?result:MenuAction.Cancel;
        }
    }
    static bool ConfirmChoice(MenuAction option) {
        switch(option) {
            case MenuAction.Open: return Brand.Ask("Open Unsplit on the next boot?","The menu will wait for your choice at the next restart. Your usual boot order and saved preferences will stay the same.","Open on next boot");
            case MenuAction.Install: return Brand.Ask("Install the boot loader?","Unsplit will be first in the firmware boot order. You can still choose Windows Boot Manager in your firmware settings.","Install boot loader");
            case MenuAction.Remove: return Brand.Ask("Remove the boot loader?","Unsplit will remove its startup entry. Your operating systems, images, settings and EFI files will stay on disk.","Remove boot loader",true);
            default: return false;
        }
    }

    static string Describe(NativeImage image) {
        return image.Title+"  ·  "+image.Token.Substring(0,8);
    }
    static string Slot(string dir,int i) { return Path.Combine(dir,"os"+i.ToString("00")); }

    static void Install(string stage,NativeImage image,Inventory pc,string menuDir,byte[] loader,BootEntry boot,ushort id,string sourceTag) {
        var win=pc.Parts[pc.OS].Id;
        var kernel=NativeImage.SizeOf(stage+@"\kernel",63L<<20);
        var initrd=NativeImage.SizeOf(stage+@"\ramdisk",128L<<20);
        image.CheckRoot(stage+@"\system.raw");
        Need(NativeImage.SizeOf(stage+@"\system.raw",128*NativeImage.GiB)==image.Size,"Unexpected disk size.");
        long ceiling=NativeImage.Ceiling(pc.Parts[pc.OS].Size);
        Need(ceiling>=image.Size && pc.Free>=43*NativeImage.GiB+image.Size,"Insufficient free space for the native copy and reserve.");
        Need(pc.EfiFree>kernel+initrd+loader.Length+(24L<<20),"Insufficient free EFI space.");
        var existing=MigrationKit.Exists(menuDir);
        var menu=menuDir+@"\menu.efi";
        if(existing) { Match(menu,loader); ClearConsumed(menuDir); }
        int index=1;
        while(index<=16 && MigrationKit.Exists(Slot(menuDir,index))) index++;
        Need(index<=16,"No empty Linux slot.");
        Need(!MigrationKit.Exists(image.Folder),"This image already exists.");
        string slot=Slot(menuDir,index);
        // All output names are fixed or derived from the validated UUID. Never
        // update a previously installed OS in place. The menu discovers ready.env last.
        string disk=image.Folder+@"\system.raw";
        bool created=false,slotCreated=false,ready=false;
        try {
            PrivateDir(image.Folder,false);
            created=true;
            NativeImage.Copy(stage+@"\system.raw",disk,image.Hash,image.Size,true);
            Need((File.GetAttributes(disk)&FileAttributes.SparseFile)!=0,"The Linux image must be sparse.");
            Need(new DriveInfo(@"C:\").AvailableFreeSpace>=43*NativeImage.GiB+(ceiling-image.Size)/32,
                 "Leave more free space on C: for shared storage metadata.");
            image.CheckRoot(disk);
            MigrationKit.Create(image.Folder+@"\manifest",image.Manifest);
            if(!existing) {
                Directory.CreateDirectory(menuDir);
                MigrationKit.Create(menu,loader);
            }
            var preferences=MenuSettings.Read(menuDir);
            preferences.Forget(index.ToString("00"));
            preferences.Save(menuDir);
            Directory.CreateDirectory(slot);
            slotCreated=true;
            NativeImage.Copy(stage+@"\kernel",slot+@"\kernel",image.Kernel,kernel);
            NativeImage.Copy(stage+@"\ramdisk",slot+@"\ramdisk",image.Ramdisk,initrd);
            MigrationKit.Create(slot+@"\checksums",image.Checksums(Path.GetFileName(slot)));
            MigrationKit.Create(slot+@"\manifest",image.Manifest);
            MigrationKit.Create(image.Folder+@"\complete",Encoding.ASCII.GetBytes(image.Token+"\n"));
            Match(menu,loader);
            PublishIndex(image.Folder,image.Title,image.Size/NativeImage.GiB,sourceTag);
            MigrationKit.Create(slot+@"\hidden.env",image.Settings(win));
            ready=true;
            QueueLinux(pc,image,menuDir,index,boot,id);
        } catch {
            // An ambiguous firmware write must leave the referenced files intact.
            if(!ready) {
                if(slotCreated) {
                    foreach(var n in new[]{"hidden.env","checksums","manifest","ramdisk","kernel"}) File.Delete(Path.Combine(slot,n));
                    Directory.Delete(slot,false);
                }
                if(created) {
                    foreach(var n in new[]{"listing","complete","manifest","system.raw"}) File.Delete(Path.Combine(image.Folder,n));
                    Directory.Delete(image.Folder,false);
                }
            }
            throw;
        }
    }

    internal static void CheckMarkers(NativeImage image,string folder) {
        Need(MigrationKit.Matches(folder+Path.DirectorySeparatorChar+"complete",image.Token+"\n"),"Incomplete image.");
        Need(!MigrationKit.Exists(Path.Combine(folder,"active09")) &&
             !Directory.EnumerateFileSystemEntries(folder,"stop09-*").Any(),"An image requires an offline filesystem check.");
    }
    internal static bool Closed(NativeImage image,string folder) {
        CheckMarkers(image,folder);
        string closed=Path.Combine(folder,"closed");
        if(!MigrationKit.Exists(closed)) return false;
        Need(MigrationKit.Matches(closed,image.Id+"\n"),"Unexpected shutdown record.");
        return true;
    }
    internal static bool ExactName(string name,string typed) {
        return !String.IsNullOrWhiteSpace(name) && String.Equals(name,typed,StringComparison.Ordinal);
    }
    internal static bool ConfirmDelete(string name,string detail) {
        using(var f=Brand.Window("Delete OS",480)) {
            var warning=Brand.Paragraph(f,detail,30,142,590,15,Brand.Rust);
            var instruction=Brand.Paragraph(f,"Type the full name exactly to confirm deletion",30,warning.Bottom+24,590,14);
            var title=Brand.Text(f,name,30,instruction.Bottom+6,590,44,15,true);
            title.TextAlign=System.Drawing.ContentAlignment.TopLeft;
            Brand.FitName(title);
            title.Height=title.GetPreferredSize(new System.Drawing.Size(title.Width,0)).Height+2;
            var input=Brand.Field(f,30,title.Bottom+14,590,"","Full OS name",false);
            input.ShortcutsEnabled=false;
            f.ClientSize=new System.Drawing.Size(650,input.Parent.Bottom+32+84);
            var remove=Brand.Button(f,"Delete OS",414,f.ClientSize.Height-63,206,null,Brand.Style.Remove);
            remove.Enabled=false;
            remove.DialogResult=DialogResult.OK;
            input.TextChanged+=delegate{remove.Enabled=ExactName(name,input.Text);};
            Brand.Dismiss(f);
            return f.ShowDialog()==DialogResult.OK && ExactName(name,input.Text);
        }
    }
    // A single readable index file lets the normal desktop find installations
    // without exposing a native disk or accepting a desktop path across UAC.
    static void ReadGrant(string path) {
        var acl=File.GetAccessControl(path);
        using(var me=WindowsIdentity.GetCurrent())
            acl.AddAccessRule(new FileSystemAccessRule(me.User,FileSystemRights.Read,AccessControlType.Allow));
        File.SetAccessControl(path,acl);
    }
    internal static void PublishIndex(string dir,string title,long gib,string digest) {
        // Directory-only access lets the desktop discover the listing. No
        // inheritable user rule on the protected native system files.
        var acl=Directory.GetAccessControl(dir);
        using(var me=WindowsIdentity.GetCurrent())
            acl.AddAccessRule(new FileSystemAccessRule(me.User,FileSystemRights.ReadAndExecute,AccessControlType.Allow));
        Directory.SetAccessControl(dir,acl);
        var file=dir+@"\listing";
        MigrationKit.Create(file,Encoding.ASCII.GetBytes(title+"\t"+gib+"\t"+digest));
        ReadGrant(file);
    }
    internal static void Owned(string folder) {
        Need(MigrationKit.Exists(folder),"Installation folder is missing.");
        var acl=Directory.GetAccessControl(folder);
        Need(acl.AreAccessRulesProtected && acl.GetOwner(typeof(SecurityIdentifier)).Equals(
            new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid,null)),"Unexpected installation permissions.");
        foreach(FileSystemAccessRule rule in acl.GetAccessRules(true,true,typeof(SecurityIdentifier))) {
            var id=(SecurityIdentifier)rule.IdentityReference;
            Need(id.IsWellKnown(WellKnownSidType.BuiltinAdministratorsSid) ||
                 id.IsWellKnown(WellKnownSidType.LocalSystemSid) ||
                 (rule.InheritanceFlags==InheritanceFlags.None &&
                  (rule.FileSystemRights & ~(FileSystemRights.ReadAndExecute|FileSystemRights.Synchronize))==0),
                 "Unexpected access to installation folder.");
        }
    }
    internal static void KnownFiles(string dir,params string[] names) {
        foreach(string f in Directory.GetFileSystemEntries(dir))
            Need(names.Contains(Path.GetFileName(f)) && MigrationKit.Exists(f) && File.Exists(f),"Unexpected files. Nothing deleted.");
    }
    internal static string ImportFolder(string token) {
        Need(Regex.IsMatch(token,@"\A[a-f0-9]{32}\z"),"Unexpected migration identity.");
        return @"C:\UnsplitImport-"+token;
    }
    internal static int ImportSize(LinuxUsage u) {
        return checked((int)Math.Max(16,(u.Estimate+NativeImage.GiB-1)/NativeImage.GiB));
    }
    static void Import(Inventory pc,string token) {
        var dir=ImportFolder(token);
        Need(pc.Admin && !pc.Example && pc.SupportedDisk && pc.Healthy && pc.Volume=="C:" &&
             pc.FileSystem=="NTFS" && pc.DiskId!=Guid.Empty,"Check the Windows disk and NTFS health before copying.");
        var candidates=pc.Parts.Where(p=>p.Type==Inventory.Linux && !p.SystemPartition && p.Id!=Guid.Empty &&
            !p.Mounted && p.Usage!=null && p.Usage.Capacity%4096==0 && p.Usage.Capacity<=4096*NativeImage.GiB).ToList();
        Need(candidates.Count>0,"No clean, supported ext4 partition on the Windows disk. Your partitions are unchanged.");
        var chosen=ChooseSource(candidates.ToArray(),pc.Free);
        if(chosen==null)throw new OperationCanceledException();
        var fresh=Inventory.Scan();
        var part=fresh.Parts.Single(p=>p.Id==chosen.Id);
        var size=ImportSize(chosen.Usage);
        Need(fresh.DiskNumber==pc.DiskNumber && fresh.DiskId==pc.DiskId && fresh.Healthy && part.Start==chosen.Start &&
            part.Size==chosen.Size && !part.Mounted && part.Usage!=null && part.Ext4Header.SequenceEqual(chosen.Ext4Header) && size<=128 &&
            fresh.Free>=part.Usage.Capacity+43*NativeImage.GiB,"Source or available space changed. Check your disk again.");
        PrivateDir(dir,false);
        string raw=dir+@"\system.raw";
        try {
            string digest=fresh.CopyOfflineRoot(part,raw);
            using(var file=File.OpenRead(raw))
                Need(file.Length==part.Usage.Capacity && NativeImage.Sha(file)==digest,"Migration copy did not verify.");
            ReadGrant(raw);
            PublishIndex(dir,"Linux partition "+part.Number+" ("+token.Substring(0,8)+")",size,digest);
        } catch {
            File.Delete(dir+@"\listing");File.Delete(raw);Directory.Delete(dir,false);
            throw;
        }
    }
    static Inventory.Part ChooseSource(Inventory.Part[] sources,long free) {
        using(var f=Brand.Window("Perform migration",524)) {
            Brand.Paragraph(f,"Choose a Linux partition to copy to Windows. Back up first. The copy includes unused space and leaves your partitions intact.",30,142,590);
            var list=new ComboBox {DropDownStyle=ComboBoxStyle.DropDownList,Font=Brand.Face(14),AccessibleName="Linux partition",DropDownWidth=590};
            list.SetBounds(30,205,590,34);f.Controls.Add(list);
            foreach(var p in sources)list.Items.Add("Partition "+p.Number+"  ·  "+p);
            var estimate=Brand.Block(f,30,252,590,92,Brand.Page,true);
            var capacity=Brand.Text(estimate,"",16,13,558,26,15,true);
            var detail=Brand.Text(estimate,"",16,43,558,39,14,false,Brand.Muted);
            detail.TextAlign=System.Drawing.ContentAlignment.TopLeft;
            Brand.Paragraph(f,"Keep Linux offline while copying. Choose a single ext4 root without separate home or boot partitions.",30,368,590,14,Brand.Muted);
            Brand.Dismiss(f,"Back");
            var copy=Brand.Button(f,"Copy to Windows",402,461,218,null,Brand.Style.Primary);
            copy.DialogResult=DialogResult.OK;
            list.SelectedIndexChanged+=delegate {
                var u=sources[list.SelectedIndex].Usage;
                long required=u.Capacity+43*NativeImage.GiB;
                int size=ImportSize(u);
                copy.Enabled=free>=required && size<=128;
                capacity.Text=Inventory.Space(u.Capacity)+" to copy  ·  "+Inventory.Space(free)+" free on Windows";
                detail.ForeColor=copy.Enabled?Brand.Muted:Brand.Rust;
                detail.Text=size>128?"Linux needs more than the 128 GiB limit.":free<required?
                    "Free "+Inventory.Space(required-free)+" more on C: to continue.":
                    "The later boot check needs up to "+Inventory.Space(u.Capacity+(44+3*size)*NativeImage.GiB)+" of working space.";
            };
            list.SelectedIndex=0;
            return f.ShowDialog()==DialogResult.OK && copy.Enabled?sources[list.SelectedIndex]:null;
        }
    }
    internal static bool MatchesImport(string token,string[] fields,NativeImage installed,string sourceTag) {
        return fields.Length==3 && fields[1]==(installed.Size/NativeImage.GiB).ToString() &&
            fields[2]==installed.Iso && MigrationKit.Hash(Encoding.ASCII.GetBytes("import-"+token+" "+installed.Iso))==sourceTag;
    }
    static void DropImport(string token,NativeImage installed=null,string sourceTag=null) {
        var dir=ImportFolder(token);
        Owned(dir);
        KnownFiles(dir,"system.raw","listing");
        var path=dir+@"\listing";
        Need(new FileInfo(path).Length<256,"Unexpected metadata.");
        var fields=File.ReadAllText(path).Split('\t');
        Need(fields.Length==3 && Regex.IsMatch(fields[0],@"\ALinux partition [0-9]+ \("+token.Substring(0,8)+@"\)\z") &&
             Regex.IsMatch(fields[2],@"\A[a-f0-9]{64}\z"),"Unexpected migration details.");
        if(installed==null) {
            if(!ConfirmDelete(fields[0],"Delete this pending installation and its files from Windows? Your original Linux partition stays intact."))
                throw new OperationCanceledException();
        } else {
            Need(MatchesImport(token,fields,installed,sourceTag),"The migration files changed.");
            Need(MigrationKit.Exists(dir+@"\system.raw"),"Missing migration files.");
            using(var input=File.OpenRead(dir+@"\system.raw"))
                Need(NativeImage.Sha(input)==installed.Iso,"Migration snapshot changed. Files kept.");
        }
        File.Delete(dir+@"\system.raw");File.Delete(path);Directory.Delete(dir,false);
    }
    internal static byte[] Once(string slot) {
        Need(Regex.IsMatch(slot,@"\A(0[1-9]|1[0-6]|consumed|menu)\z"),"Invalid boot slot.");
        return Encoding.ASCII.GetBytes(("# GRUB Environment Block\nus_once="+slot+"\n").PadRight(1024,'#'));
    }
    static void ClearConsumed(string dir) {
        var path=dir+@"\once.env";
        if(!MigrationKit.Exists(path))return;
        Match(path,Once("consumed"));
        File.Delete(path);
    }
    static void QueueOnce(string dir,int index,BootEntry boot,ushort id,Inventory pc=null) {
        string path=dir+@"\once.env";
        var bytes=Once(index==0?"menu":index.ToString("00"));
        MigrationKit.Create(path,bytes);
        try {
            if(pc!=null)boot.QueueFromWindows(id,pc.Parts.Single(p=>p.Type==Inventory.Esp && p.SystemPartition),pc.Sector);
            else boot.Queue(id);
        }
        catch {
            // The restart trial recovers both selections from its journal.
            if(pc==null) { Match(path,bytes); File.Delete(path); }
            throw;
        }
    }
#if RESTART_TRIAL || POWER_AWARE
    static void CheckSwitch(Inventory pc,BootEntry boot,ushort id) {
        boot.RequireWindowsDefault(pc.Parts.Single(p=>p.Type==Inventory.Esp && p.SystemPartition),pc.Sector);
        Need(!boot.Registered(id),"Use a temporary boot entry for this switch.");
    }
    static void CancelSwitch(string dir,int index,BootEntry boot,ushort slot) {
        var once=dir+@"\once.env";
        if(MigrationKit.Exists(once)) {
            var selection=Once(index.ToString("00"));
            if(!MigrationKit.Matches(once,Encoding.ASCII.GetString(Once("consumed"))))Match(once,selection);
            boot.CancelOwnedNext(slot);
            File.Delete(once);
        }
    }
    static void WithdrawUnused(Inventory pc,NativeImage image,string dir,int index,BootEntry boot,ushort id) {
        Owned(image.Folder);
        CheckMarkers(image,image.Folder);
        var host=pc.Parts[pc.OS].Id;
        var root=new Guid(image.Id);
        if(!RestartRequest.Ext4Checked(image.Folder,host,root) && MigrationKit.Exists(Path.Combine(image.Folder,"switch")))
            RestartRequest.Cancel(image.Folder,host,root,slot=>CancelSwitch(dir,index,boot,slot));
        Need(!MigrationKit.Exists(Path.Combine(image.Folder,"restart.req")),"Unexpected restart request.");
        CheckSwitch(pc,boot,id);
        ClearConsumed(dir);
    }
#endif
    static void QueueLinux(Inventory pc,NativeImage image,string dir,int index,BootEntry boot,ushort id) {
#if RESTART_TRIAL || POWER_AWARE
        if(RestartOnly) {
            WithdrawUnused(pc,image,dir,index,boot,id);
            RestartRequest.Arm(pc.Parts[pc.OS].Id,new Guid(image.Id),id,()=>QueueOnce(dir,index,boot,id,pc),
                slot=>CancelSwitch(dir,index,boot,slot));
            return;
        }
#endif
        QueueOnce(dir,index,boot,id);
    }
    static int OsChoice(NativeImage image,bool closed,bool visible) {
        using(var f=Brand.Window("Manage OS",504)) {
            var name=Brand.Text(f,Describe(image),30,141,590,42,15,true);
            name.TextAlign=System.Drawing.ContentAlignment.TopLeft;
            Brand.FitName(name);
            Brand.Text(f,visible?"In the Unsplit boot menu":"Outside the regular boot menu",30,184,590,30,14,false,Brand.Teal);
            int result=0;
            Action<int,string,int,string,Brand.Style> action=(id,title,y,description,style)=>{
                var b=Brand.Button(f,title,30,y,210,delegate{result=id;f.DialogResult=DialogResult.OK;},style);
                b.Enabled=id!=2 || visible || closed;
                Brand.Text(f,description,260,y,360,42,14,false,Brand.Muted);
            };
            action(1,"Boot once",232,RestartOnly?"Save your work first. Restart immediately after choosing this.":"Start this OS natively on the next restart.",closed && !visible && !RestartOnly?Brand.Style.Normal:Brand.Style.Primary);
            if(!RestartOnly) action(2,visible?"Hide from menu":"Activate",290,visible?"Keep its files on this PC.":closed?"Add it to the menu at every startup.":"Boot once and shut down cleanly first.",closed && !visible?Brand.Style.Primary:Brand.Style.Normal);
            action(3,"Delete OS",348,"Remove this OS and its boot files.",Brand.Style.Danger);
            Brand.Dismiss(f,"Back");
            return f.ShowDialog()==DialogResult.OK?result:0;
        }
    }
    internal const int TrialQueued=10, CleanupPending=11;
    static void Forget(string dir,int index) {
        var settings=MenuSettings.Read(dir);
        settings.Forget(index.ToString("00"));
        settings.Save(dir);
    }
    static int ManageOne(Inventory pc,NativeImage image,bool closed,bool visible,string dir,int index,BootEntry boot,ushort id,bool activate,bool delete) {
        Need(!RestartOnly || (!activate && !visible),"Only one-time Windows restarts are supported.");
        string slot=Slot(dir,index);
        var ready=slot+@"\ready.env";
        var hidden=slot+@"\hidden.env";
        if(activate) Need(closed && !visible,"A clean shutdown of this hidden system is required.");
        int choice=delete?3:activate?2:OsChoice(image,closed,visible);
        if(choice==1) {
            QueueLinux(pc,image,dir,index,boot,id);return visible?0:TrialQueued;
        }
        if(choice==2 && !visible && closed && Brand.Ask("Activate Linux?",image.Title+"\n\nConfirm that you signed in and checked your hardware. Unsplit will add this OS to the startup menu and put Unsplit first in your firmware boot order.","Activate",false,Describe(image)+"\n"+image.Folder)) {
            boot.Keep(id);
            File.Move(hidden,ready);
            return 0;
        }
        if(choice==2 && visible && Brand.Ask("Hide this OS?","You can still boot it once from Installed OSes. Other systems keep their menu entries.","Hide from menu")) {
            Forget(dir,index);
            File.Move(ready,hidden);
            return 0;
        }
        if(choice!=3)throw new OperationCanceledException();
        Owned(image.Folder);
        if(RestartOnly)KnownFiles(image.Folder,"manifest","complete","listing","closed","system.raw","restart.req","switch");
        else KnownFiles(image.Folder,"manifest","complete","listing","closed","system.raw");
        KnownFiles(slot,"manifest","checksums","kernel","ramdisk",visible?"ready.env":"hidden.env");
        bool last=Enumerable.Range(1,16).All(n=>n==index || !MigrationKit.Exists(Slot(dir,n)));
        if(!ConfirmDelete(image.Title,"Permanently delete the native system in slot "+index.ToString("00")+" and all its files. "+(last?"This also removes the last Unsplit firmware entry. ":"")+"Your original partitions stay intact.\n"+image.Folder))
            throw new OperationCanceledException();
#if RESTART_TRIAL || POWER_AWARE
        if(RestartOnly)WithdrawUnused(pc,image,dir,index,boot,id);
#endif
        Forget(dir,index);
        if(last && boot.Matches(id))boot.Remove(id);
        // Unpublish first. Never recursively remove a folder or follow a link.
        if(visible)File.Move(ready,hidden);
        File.Delete(image.Folder+@"\system.raw");
        if(RestartOnly)File.Delete(image.Folder+@"\switch");
        foreach(var n in new[]{"closed","complete","manifest","listing"})File.Delete(Path.Combine(image.Folder,n));
        Directory.Delete(image.Folder,false);
        foreach(var n in new[]{"hidden.env","checksums","kernel","ramdisk","manifest"})File.Delete(Path.Combine(slot,n));
        Directory.Delete(slot,false);
        return 0;
    }
    static int Manage(Inventory pc,string dir,byte[] menu,BootEntry boot,ushort id,string token=null,bool activate=false,bool delete=false) {
        var loader=Path.Combine(dir,"menu.efi");
        bool exists=MigrationKit.Exists(dir);
        if(exists) {
            Match(loader,menu);
            if(!RestartOnly)ClearConsumed(dir);
        } else Need(token==null && !boot.Matches(id),"Missing Unsplit boot files.");
        var slots=new System.Collections.Generic.List<string>{"windows"};
        var labels=new System.Collections.Generic.List<string>{"Microsoft Windows"};
        for(int i=1;exists && i<=16;i++) {
            string slot=Slot(dir,i);
            if(!MigrationKit.Exists(slot)) continue;
            var image=NativeImage.Read(slot);
            bool visible=MigrationKit.Exists(slot+@"\ready.env");
            Need(visible!=MigrationKit.Exists(slot+@"\hidden.env"),"Incomplete boot slot.");
            if(token==null && !visible || token!=null && image.Token!=token)continue;
            Match(slot+(visible?@"\ready.env":@"\hidden.env"),image.Settings(pc.Parts[pc.OS].Id));
            Match(slot+@"\checksums",image.Checksums(Path.GetFileName(slot)));
            foreach(var n in new[]{"kernel","ramdisk"}) {
                string file=Path.Combine(slot,n);
                NativeImage.SizeOf(file,128L<<20);
                using(var f=File.OpenRead(file))
                    Need(NativeImage.Sha(f)==(n=="kernel"?image.Kernel:image.Ramdisk),"Boot component changed.");
            }
            Need(MigrationKit.Exists(image.Folder),"Missing native image.");
            Match(image.Folder+@"\manifest",image.Manifest);
            bool closed;
#if RESTART_TRIAL || POWER_AWARE
            if(RestartOnly) {
                CheckMarkers(image,image.Folder);
                closed=RestartRequest.Ext4Checked(image.Folder,pc.Parts[pc.OS].Id,new Guid(image.Id));
            } else
#endif
            closed=Closed(image,image.Folder);
            image.CheckRoot(image.Folder+@"\system.raw",NativeImage.Ceiling(pc.Parts[pc.OS].Size));
            if(token!=null)return ManageOne(pc,image,closed,visible,dir,i,boot,id,activate,delete);
            Need(closed,"An active OS has no clean shutdown record.");
            slots.Add(i.ToString("00"));
            labels.Add(image.Title+" (Unsplit "+i.ToString("00")+")");
        }
        Need(token==null,"That OS could not be found.");
        var settings=exists?MenuSettings.Read(dir):new MenuSettings();
        if(!slots.Contains(settings.Default))settings.Default="windows";
        if(!slots.Contains(settings.Last))settings.Last="windows";
        bool installed=boot.Registered(id);
        var choice=Choice(settings,slots.ToArray(),labels.ToArray(),installed);
        if(choice==MenuAction.Cancel)throw new OperationCanceledException();
        if(choice==MenuAction.Remove && installed) {boot.Remove(id);return 0;}
        if(!exists) {
            Need(!MigrationKit.Exists(dir),"The boot folder changed.");
            Directory.CreateDirectory(dir);
            MigrationKit.Create(loader,menu);
        }
        Match(loader,menu);
        settings.Save(dir);
        if(choice==MenuAction.Apply)return 0;
        if(choice==MenuAction.Install && !installed)boot.Keep(id);
        else if(choice==MenuAction.Open)QueueOnce(dir,0,boot,id);
        else throw new OperationCanceledException();
        return 0;
    }
    internal static int MainAction(string[] args) {
        int result=0;
        try {
            using(var mutex=new Mutex(false,@"Global\UnsplitMigration")) {
                Need(mutex.WaitOne(0),"Another installation is running.");
                try {
                    Inventory pc=Inventory.Scan();
                    if(args.Length==2 && args[0]=="--native-drop-import" && pc.Admin) { DropImport(args[1]);return 0; }
                    if(args.Length==2 && args[0]=="--native-import") {
                        Need(SystemInformation.PowerStatus.PowerLineStatus==PowerLineStatus.Online,"Connect AC power.");
                        Import(pc,args[1]);return 0;
                    }
#if SIGNED_PROFILES
                    if(args.Length==5 && args[0]=="--native-sign") {
                        var image=NativeProfile.Stage(pc,args);
                        if(args[4].StartsWith("import-",StringComparison.Ordinal)) {
                            try { DropImport(args[4].Substring(7),image,args[3]); }
                            catch(Exception) {return CleanupPending;}
                        }
                        return 0;
                    }
                    if(args.Length==2 && args[0]=="--native-os" && Regex.IsMatch(args[1],@"\A[a-f0-9]{32}\z") &&
                       MigrationKit.Exists(@"C:\UnsplitOS-"+args[1]+@"\request")) {
                        ProfilePrompt.ManageNative(args[1]);
                        return 0;
                    }
#endif
                    NativeImage.Preflight(pc);
                    Need(PowerMatches(pc.HibernationEnabled),
                        "The Windows power settings changed. Reopen Unsplit.");
                    Need(SystemInformation.PowerStatus.PowerLineStatus==PowerLineStatus.Online,"Connect AC power.");
                    var esp=pc.Parts.Single(p=>p.Type==Inventory.Esp && p.SystemPartition);
                    var menu=Menu(esp.Id);
                    var nv=new WindowsUefi();
                    Need(RestartOnly || nv.Read("BootNext")==null,"Another one-time boot is pending.");
                    var boot=Boot(pc,nv);
                    ushort id=0;
                    foreach(int n in Enumerable.Range(256,256)) {
                        if(!boot.Matches((ushort)n)) continue;
                        Need(id==0,"Multiple identical boot entries.");
                        id=(ushort)n;
                    }
                    if(id==0) id=boot.Allocate();
#if RESTART_TRIAL || POWER_AWARE
                    if(RestartOnly) {
                        Need(args.Length>0 && (args[0]==StageAction || args[0]=="--native-os" ||
                            args[0]=="--native-delete"),"Use Boot once in Windows while hibernation is enabled.");
                        if(args[0]==StageAction) {
                            CheckSwitch(pc,boot,id);
                            RestartRequest.CheckUpdates();
                        }
                    }
#endif
                    MigrationRunner.WithEsp(esp.Id,efi=>{
                        var dir=efi+MenuDirectory;
                        if (args.Length==1 && args[0]=="--native-menu") Manage(pc,dir,menu,boot,id);
                        else if(args.Length==2 && (args[0]=="--native-os" || args[0]=="--native-activate" || args[0]=="--native-delete")) {
                            Need(Regex.IsMatch(args[1],@"\A[a-f0-9]{32}\z"),"Invalid OS identity.");
                            result=Manage(pc,dir,menu,boot,id,args[1],args[0]=="--native-activate",args[0]=="--native-delete");
                        } else {
                            Need(args.Length==5 && args[0]==StageAction && Regex.IsMatch(args[4],@"\A(import-[a-f0-9]{32}|vm-[a-z0-9_]{8})\z") && Regex.IsMatch(args[3],@"\A[a-f0-9]{64}\z"),"Unexpected arguments.");
                            var stage=Stage(args[1]);
                            var image=NativeImage.Read(stage);
                            Need(MigrationKit.Hash(image.Manifest)==args[2],"Staged files changed.");
                            Install(stage,image,pc,dir,menu,boot,id,args[3]);
                            // Retire only the exact verified migration snapshot after EFI readback.
                            // Cleanup failure must never turn a queued boot into a second install.
                            if(args[4].StartsWith("import-",StringComparison.Ordinal)) {
                                try { DropImport(args[4].Substring(7),image,args[3]); }
                                catch(Exception) { result=CleanupPending; }
                            }
                        }
                    });
                } finally { mutex.ReleaseMutex(); }
            }
            return result;
        } catch (OperationCanceledException) {return 2;}
        catch(Exception ex) {
            MessageBox.Show(ex.Message+(RestartOnly?"\n\nStart Windows Boot Manager directly and check Installed OSes.":
                "\n\nIf a firmware operation was interrupted, use Windows Boot Manager and review Boot menu."),
                "Unsplit stopped",MessageBoxButtons.OK,MessageBoxIcon.Warning);
            return 1;
        }
    }
}
