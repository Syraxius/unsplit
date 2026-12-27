#if NATIVE_ISO
using System;
using System.Drawing;
using System.IO;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;
using Style = Brand.Style;

sealed partial class Planner {
    // Do not treat missing measurements as successful checks. The elevated
    // installer always repeats its own preflight against the actual image.
    sealed class Probe {
        public string Kvm;
        public bool Qemu,Gui,Firmware;
        public long Free;
        public static Probe Read(string result) {
            if(!Regex.IsMatch(result,@"\A(ok|denied|root|missing) [01] [01] [01] (-1|\d{1,19})\z")) return null;
            var f=result.Split(' ');
            long free;
            if(!long.TryParse(f[4],out free))return null;
            return new Probe {Kvm=f[0],Qemu=f[1]=="1",Gui=f[2]=="1",Firmware=f[3]=="1",Free=free};
        }
    }
    async void Requirements(Entry item=null) {
        if(busy || transfer!=null) return;
        StartPage(item==null?0:1,"Checking this PC","Checking storage and startup settings…");
        Working(true);
        var progress=new ProgressBar {Style=ProgressBarStyle.Marquee,MarqueeAnimationSpeed=35,AccessibleName="Checking your PC"};
        progress.SetBounds(36,154,752,10);page.Controls.Add(progress);
        Inventory pc=null;
        string vm="";
        bool plugged=SystemInformation.PowerStatus.PowerLineStatus==PowerLineStatus.Online;
        try {
            var scan=Task.Run(()=>Inventory.Scan());
            try { vm=await Task.Run(()=>RunVm("--probe",false)); } catch(Exception) { }
            try { pc=await scan; } catch(Exception) { }
        } finally {Working(false);}
        Checklist(pc,vm,plugged,item);
    }
    static void CheckItem(Control panel,int i,string title,bool? ok,string detail) {
        int y=i*50+3;
        var ink=ok==true?Brand.Teal:ok==false?Brand.Rust:Brand.Muted;
        var mark=Brand.Block(panel,17,y+13,23,23,ok==true?Brand.Soft:ok==false?Brand.Warn:Brand.Page);
        if(ok==true) {
            mark.Paint+=delegate(object s,PaintEventArgs e){
                e.Graphics.SmoothingMode=System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
                using(var pen=new Pen(Brand.Teal,2.3f))
                    e.Graphics.DrawLines(pen,new[]{new Point(5,11),new Point(10,16),new Point(18,7)});
            };
        } else Brand.Text(mark,ok==false?"!":"?",0,0,23,23,14,true,ink).TextAlign=ContentAlignment.MiddleCenter;
        string status=ok==true?"Pass":ok==false?"Check":"Unknown";
        Brand.Text(panel,title,51,y,205,49,14,true).AccessibleName=title+", "+status;
        var label=Brand.Text(panel,detail,258,y,467,49,13,false,ink);
        label.AutoEllipsis=true;
        if(i<5)Brand.Block(panel,16,y+49,719,1,Brand.Rule);
    }
    static void SetupHelp() {
        using(var f=Brand.Window("Finish setting up Ubuntu",459)) {
            Brand.Text(f,"1. Install Ubuntu on WSL 2",30,133,588,36,16,true);
            Brand.Paragraph(f,"Open Ubuntu once and create a regular user account. If Ubuntu is missing, follow Microsoft’s installation guide first.",30,178,590,14);
            Brand.Text(f,"2. Run this command in Ubuntu",30,246,588,35,16,true);
            Brand.Field(f,30,281,590,"sudo apt install python3 qemu-system-x86 qemu-system-gui ovmf","Ubuntu setup command",true);
            Brand.Text(f,"Return here and choose Check again.",30,324,588,38,14,false,Brand.Muted);
            Brand.Button(f,"Microsoft’s WSL guide",30,396,244,delegate {
                try { System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("https://learn.microsoft.com/en-us/windows/wsl/install"){ UseShellExecute=true }); }
                catch(Exception) { Brand.Ask("WSL guide","Visit https://learn.microsoft.com/en-us/windows/wsl/install in your browser.",null); }
            });
            var back=Brand.Button(f,"Back",450,396,170,null,Style.Primary);
            back.DialogResult=DialogResult.OK;
            f.ActiveControl=back;
            f.ShowDialog();
        }
    }
    void Checklist(Inventory pc,string result,bool plugged,Entry item) {
        bool native=item!=null;
        StartPage(native?1:0,native?"Native boot requirements":"Virtualized environment",
            native?item.Title:"We’ll open your distribution’s installer in a temporary virtualized environment.",osName:native);
        var p=Surface(ContentTop,306);
        var probe=Probe.Read(result);
        bool? unknown=null;
        bool usable=probe!=null && probe.Kvm!="root";
        bool denied=usable && probe.Kvm=="denied";
        bool ready=usable && (probe.Kvm=="ok" || denied) && probe.Qemu;
        bool signing=false;
#if SIGNED_PROFILES
        signing=native && pc!=null && pc.SecureBoot=="On";
#endif
        if(!native) {
            CheckItem(p,0,"Ubuntu on WSL 2",usable,usable?"Ubuntu and Python are ready.":probe==null?"Open Ubuntu on WSL 2 and check that Python 3 is installed.":"Set a regular Ubuntu user as the default in WSL.");
            CheckItem(p,1,"Virtualization",usable?probe.Kvm=="ok":unknown,!usable?"Check Ubuntu first.":denied?"You’ll be asked for permission when you start.":probe.Kvm=="ok"?"Ready.":"Check virtualization support in WSL 2.");
            CheckItem(p,2,"Setup tools",usable?probe.Qemu:unknown,!usable?"Check Ubuntu first.":probe.Qemu?"Installed.":"Install the required Ubuntu packages in the setup guide.");
            CheckItem(p,3,"Installer window",usable?probe.Gui:unknown,!usable?"Check Ubuntu first.":probe.Gui?"Ready.":"Check WSLg from your signed-in Windows desktop.");
            CheckItem(p,4,"Startup files",usable?probe.Firmware:unknown,!usable?"Check Ubuntu first.":probe.Firmware?"Ready.":"Install the ovmf package in Ubuntu.");
            long need=(diskGiB+44)*NativeImage.GiB+isoBytes;
            long free=usable && pc!=null && probe.Free>=0 && pc.Volume=="C:"?Math.Min(pc.Free,probe.Free):-1;
            CheckItem(p,5,"Free space",free<0?unknown:free>=need,free<0?"Check available space on C: and in WSL.":Inventory.Space(free)+" available. Allow "+Inventory.Space(need)+" including the ISO.");
            ready=ready && probe.Gui && probe.Firmware && free>=need && isoBytes>0 && expectedHash.Length==64 && (pinnedHash==""||pinnedHash==expectedHash);
        } else {
            bool disk=pc!=null && pc.Problem.Length==0;
            bool? healthy=disk && pc.Admin?pc.Windows11 && pc.Volume=="C:" && pc.SupportedDisk && pc.FileSystem=="NTFS" && pc.Healthy:unknown;
            bool? clear=pc==null||pc.Encryption=="Unknown"?unknown:pc.Encryption=="Decrypted";
            bool? secure=pc==null||pc.SecureBoot=="Unknown"?unknown:pc.SecureBoot=="Off";
            bool? power=pc==null?unknown:!pc.HibernationEnabled;
            bool restart=NativeSetup.RestartOnly || (NativeSetup.PowerAware && power==false);
            if(signing) {
                secure=true;
                restart=true;
                if(pc.Encryption=="BitLocker protected")clear=pc.Admin?
#if SIGNED_PROFILES
                    NativeProfile.Supports(pc,true,NativeProfile.PairingId(pc)):unknown;
#else
                    false:unknown;
#endif
            }
            if(restart)power=unknown;
            long need=(43L+2*item.Size)*NativeImage.GiB;
            bool? space=pc==null || pc.Free<0?unknown:pc.Free>=need && (pc.EfiFree<0 || pc.EfiFree>24L*1024*1024);
            CheckItem(p,0,"Windows disk",healthy,healthy==true?"Healthy NTFS system drive.":healthy==false?"Requires Windows 11 with GPT and a healthy NTFS drive.":"Windows will check this after approval.");
            CheckItem(p,1,"Drive encryption",clear,signing && pc.Encryption=="BitLocker protected"?
                (clear==true?"Experimental TPM pairing. Keep your recovery key offline.":"Requires XTS, TPM 2.0 and a recovery protector."):
                pc==null || (clear==null && !pc.Admin)?
                "Windows will check this after approval.":pc.NativeEncryptionMessage());
            CheckItem(p,2,"Secure Boot",secure,signing?"On. Prepare files for an independent signer.":secure==true?"Already off.":secure==false?"Use a matching signed profile. Keep Secure Boot on.":"Windows will check this after approval.");
            CheckItem(p,3,"Windows shutdown",power,restart?"Use Restart from Windows. Keep Windows Boot Manager first.":power==true?"Hibernation is off. Fast Startup is unavailable.":power==false?"This build can’t boot Linux with hibernation on.":"Windows will check this after approval.");
            CheckItem(p,4,"Space on Windows",space,space==false?"Check EFI space and allow at least "+Inventory.Space(need)+" on C:.":"Allow at least "+Inventory.Space(need)+" on C: plus temporary working space.");
            CheckItem(p,5,"Power",plugged,plugged?"Connected to AC power.":"Plug in this PC first.");
            ready=ready && healthy!=false && clear!=false && secure!=false && power!=false && space!=false && plugged;
        }
        bool encrypted=native && pc!=null && pc.Encryption=="BitLocker protected";
        string message=signing?(encrypted?"Experimental encrypted startup. ":"")+"You’ll need a trusted Linux builder to review and sign this installation. Unsplit saves the verified image on C: and leaves the boot order unchanged.":
            encrypted?"Keep encryption on. Experimental encrypted boot needs a matching signed profile. Open Secure Boot to import it. Never enter a recovery key in Windows setup.":
            !ready && native && (!usable || !probe.Qemu || (!denied && probe.Kvm!="ok"))?"Check Ubuntu on WSL 2 and the setup tools before preparing Linux.":
            native && ready?"Back up your PC first. Linux will have full access to your drives. Unsplit will verify Linux, add EFI startup files and remove the temporary setup disk. Your usual boot order stays the same.":
            ready?"Use the blank disk in the installer. Your PC’s drives stay separate.":"Resolve the items above, then check again.";
        Brand.Text(page,message,36,451,750,78,14,false,Brand.Muted).Name="requirementsStatus";
        Footer(native?"Back to OS":"Back to ISO",delegate{if(native)Detail(item,"");else ConfigureIso();});
        if(!usable || !probe.Qemu || !native && (!probe.Gui || !probe.Firmware))
            FooterAction("Setup help",212,152,delegate{SetupHelp();},Style.Link);
        FooterAction("Check again",380,168,delegate{Requirements(item);},Style.Link);
        Forward(signing?"Prepare to sign":native?"Boot once":"Start installer",delegate{Execute(item,signing);}).Enabled=ready;
    }
}
#endif
