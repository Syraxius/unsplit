using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

sealed partial class Planner {
    internal static void CheckPairedMint(string token) {
        NativeImage.Check(BootProfile.ValidDigest(token) && Entry.PairedMint(@"C:\Unsplit-"+token)!=null,
            "This Mint installation changed. Refresh Installed OSes.");
    }
    void SignedMenuPage(string result="") {
        StartPage(2,"Boot menu","Secure Boot is on. Use your signed startup profile to manage the boot menu.");
        var p=Surface(ContentTop,202);
        Note(p,23,"Startup preferences","To change the default OS or countdown, open Settings in the Unsplit menu when your PC starts.");
        Note(p,111,"Check your menu","For an active signed menu, choose Manage startup and then Check startup. To put Windows first again, open Recovery options.");
        Brand.Text(page,result,36,380,751,66,14,false,Brand.Muted);
        Footer("Get started",delegate { Home(); });
        FooterAction("Secure Boot",380,168,delegate { SecurePage(); },Brand.Style.Link);
        Forward("Manage startup",delegate { SecureAdmin(false,true); });
    }
    void SecurePage(string result="") {
        StartPage(navigation.Count-1,"Secure Boot","Use a verified startup profile for this PC. Leave Windows security settings unchanged.");
        var p=Surface(ContentTop,316);
        Note(p,10,"Signed startup files","Choose the profile from your trusted builder and compare its SHA-256 with the copy you received separately. Keep the profile private.");
        Note(p,110,"Approve the key on this PC","Follow the instructions in MokManager. Check both fingerprint rows before entering the private code. Skip enrollment if this key is already approved.");
        Note(p,210,"Test before activation","Try Linux once. After a clean restart, return to Windows to verify the shutdown records and activate a supported menu.");
        Brand.Text(page,result==""?"For a new installation, choose Prepare to sign in the Linux setup wizard. Encrypted startup is experimental. Never enter a recovery password in this app.":result,36,461,746,87,14,false,Brand.Muted);
        Footer("Get started",delegate {Home();});
        FooterAction("Import profile",318,218,delegate {SecureAdmin(true);});
        Forward("Manage startup",delegate {SecureAdmin(false);});
    }
    void SigningReady(NativeImage image,bool cleanup) {
        StartPage(1,"Ready for signing",image.Title,osName:true);
        var p=Surface(ContentTop,288);
        Note(p,18,"Your startup files",image.Folder);
        Note(p,112,"Have the files reviewed","On a trusted Linux builder, review request, manifest, kernel and ramdisk before signing. Keep system.raw on this PC.");
        Note(p,208,"Return with your profile","Import the signed .usboot file and verify the separate SHA-256. No restart has been scheduled.");
        if(cleanup)Brand.Text(page,"Setup files remain on this PC. Check Installed OSes.",36,461,746,46,14,false,Brand.Muted);
        Footer("Installed OSes",delegate {Library();});
        Forward("Import profile",delegate {SecureAdmin(true);});
    }
    async void SecureAdmin(bool import,bool fromMenu=false) {
        if(busy)return;
        Working(true);
        int code;
        try {code=await Task.Run(()=>NativeSetup.Elevate(import?"--import-profile":"--boot-profile"));}
        catch(Exception) {code=2;}
        finally { Working(false); }
        if(fromMenu) {
            SignedMenuPage(code==1?"Review the Windows message before continuing.":"");
            return;
        }
        SecurePage(code==0 && import?"The profile is saved on this PC. Open Manage startup when you’re ready.":
            code==1?"Review the Windows message before continuing.":"");
    }
}

// These dialogs run in the elevated process on the physical Windows desktop.
// It never reads a secret or a path from another process's command line.
static class ProfilePrompt {
    static readonly StringBuilder messages=new StringBuilder();
    internal static void WriteLine(string line) {messages.AppendLine(line);}
    static string TakeMessages() {
        string text=messages.ToString().Trim();
        messages.Clear();
        return text;
    }
    static string Input(string title,string text,int limit,bool digest=false) {
        OwnerTrial.RequireConsole();
        using(var f=Brand.Window(title,522)) {
            var info=new TextBox {ReadOnly=true, Multiline=true, ScrollBars=ScrollBars.Vertical, BorderStyle=BorderStyle.None,
                BackColor=Brand.White, ForeColor=Brand.Ink, Font=Brand.MonoFace, Text=text, TabStop=false};
            info.SetBounds(30,138,590,214);
            f.Controls.Add(info);
            var input=new TextBox {Font=Brand.MonoFace,MaxLength=limit,ShortcutsEnabled=digest,AccessibleName=title};
            input.SetBounds(30,373,590,36);
            f.Controls.Add(input);
            Brand.Dismiss(f);
            var ok=Brand.Button(f,"Continue",414,459,206,null,Brand.Style.Primary);
            ok.Enabled=false;
            ok.DialogResult=DialogResult.OK;
            input.TextChanged+=delegate {
                ok.Enabled=digest?BootProfile.ValidDigest(input.Text.ToLowerInvariant()):input.Text.Length>0;
            };
            f.Shown+=delegate { input.Focus(); };
            if(f.ShowDialog()!=DialogResult.OK)throw new OperationCanceledException();
            OwnerTrial.RequireConsole();
            return input.Text;
        }
    }
    internal static string ReadLine() {
        return Input("Confirm on this PC",TakeMessages(),16);
    }
    internal static bool Approve(BootProfile profile) {
        return Brand.Ask("Save this startup profile?",profile.Title+
            "\nThis lets Unsplit manage the signed files for this PC. Enrollment and boot changes require separate actions.",
            "Save profile",false,"Owner certificate SHA-256\n"+profile.Fingerprint);
    }
    static BootProfile Import(string pairedToken=null) {
        using(var f=new OpenFileDialog {Title="Select a verified profile on C:",Filter="Unsplit boot profile (*.usboot)|*.usboot",
            RestoreDirectory=true,CheckFileExists=true,Multiselect=false}) {
            if(f.ShowDialog()!=DialogResult.OK)throw new OperationCanceledException();
            var digest=Input("Verify the profile","Paste the SHA-256 supplied independently by the trusted builder. A checksum from the same download cannot establish who built it. Never enter a recovery key here.",64,true);
            return BootProfile.Import(f.FileName,digest.ToLowerInvariant(),pairedToken);
        }
    }
    static BootProfile Select(string pairedToken) {
        var ids=BootProfile.Registered().Where(id=>pairedToken==null ||
            BootProfile.Load(id).PairedToken==pairedToken).ToArray();
        if(pairedToken!=null && ids.Length==0) {
            if(!Brand.Ask("Connect Mint to this app?",
                "Import the verified startup profile for this installation to manage its signed boot menu. You can still start Mint without importing it.",
                "Import profile"))throw new OperationCanceledException();
            return Import(pairedToken);
        }
        NativeImage.Check(ids.Length>0,"Choose Import profile first. Use the signed package for this PC.");
        if(ids.Length==1)return BootProfile.Load(ids[0]);
        using(var f=Brand.Window("Choose a startup profile",420)) {
            var list=new ListBox {Font=Brand.MonoFace,HorizontalScrollbar=true,AccessibleName="Profiles by SHA-256"};
            list.SetBounds(30,153,590,157);
            list.Items.AddRange(ids);
            f.Controls.Add(list);
            Brand.Dismiss(f);
            var choose=Brand.Button(f,"Open",414,357,206,null,Brand.Style.Primary);
            choose.DialogResult=DialogResult.OK;
            choose.Enabled=false;
            list.SelectedIndexChanged+=delegate {choose.Enabled=list.SelectedIndex>=0;};
            if(f.ShowDialog()!=DialogResult.OK)throw new OperationCanceledException();
            return BootProfile.Load((string)list.SelectedItem);
        }
    }
    internal static void ManageNative(string token) {
        OwnerTrial.RequireConsole();
        string folder=@"C:\UnsplitOS-"+token;
        NativeSetup.Owned(folder);
        NativeImage image=NativeImage.Read(folder);
        NativeImage.Check(image.Token==token,"Incorrect installation folder.");
        foreach(string id in BootProfile.Registered()) {
            var profile=BootProfile.Load(id);
            if(profile.Native==null || profile.Build!=token)continue;
            Execute(profile,ActionFor(profile,false));
            return;
        }
        bool import=false,delete=false;
        using(var form=Brand.Window("Ready for signing",458)) {
            Brand.Text(form,image.Title,30,132,590,32,16,true,Brand.Teal);
            Brand.Paragraph(form,"Have a trusted builder review request, manifest, kernel and ramdisk. Import the signed profile when ready. Keep system.raw private.",30,178,590);
            Brand.Text(form,folder,30,275,590,62,14,false,Brand.Muted);
            Brand.Dismiss(form,"Close");
            Brand.Button(form,"Delete OS",202,395,176,delegate {delete=true; form.Close();},Brand.Style.Danger);
            Brand.Button(form,"Import profile",386,395,234,delegate {import=true; form.Close();},Brand.Style.Primary);
            form.ShowDialog();
        }
        if(import)Import();
        if(delete)NativeProfile.DeletePending(image);
    }
    static string ActionFor(BootProfile profile,bool advanced) {
        string action=null;
        using(var f=Brand.Window(advanced?"Recovery options":"Signed startup",562)) {
            Brand.Text(f,profile.Title+"    /    "+profile.Build.Substring(0,8),30,128,590,32,15,true,Brand.Teal);
            string advice=advanced?"Keep Windows Boot Manager available. A change to the boot order leaves Linux and your files in place.":
                profile.Native!=null && profile.Native.RecoveryId!=Guid.Empty?
                    "Experimental TPM pairing. Match the recovery key ID. Only enter recovery digits on the signed Linux startup screen.":
                profile.Native!=null && !profile.Permanent?(profile.Encrypted?"Experimental TPM startup. Keep a recovery copy offline. The first restart requires your registered startup USB.":
                    "Approve the owner key once. Use Boot once here for each Linux session. Restart from Windows."):
                profile.Permanent?"After the one-time boot, return to Windows and choose Verify and activate. For an active menu, use Check startup.":
                profile.Encrypted?"Experimental. Keep Windows first and a verified recovery copy offline. Linux administrators can read Windows data. Never enter the recovery key in this app.":
                "Keep Windows first. Make a note of the shutdown code shown by Mint and verify it here when you return.";
            Brand.Text(f,advice,30,167,590,83,15,false,Brand.Muted);
            Action<int,string,string> add=(i,label,key)=>{
                var b=Brand.Button(f,label,30+(i%2)*300,270+63*(i/2),288,delegate {action=key; f.Close();},
                    key=="activate"?Brand.Style.Primary:Brand.Style.Normal);
                b.Name=key;
            };
            if(advanced) {
                add(0,"Cancel one-time boot","cancel-boot");
                add(1,"Cancel enrollment","cancel-enroll");
                add(2,"Withdraw owner key","remove");
                add(3,"Cancel key withdrawal","cancel-remove");
                if(profile.Permanent) {
                    add(4,"Restore Windows first","windows");
                    add(5,"Retry interrupted trial","retry");
                }
            } else {
                add(0,profile.Permanent?"Check before setup":"Check this PC",profile.Permanent?"check":"status");
                add(1,profile.Native!=null && !profile.Permanent?"Enroll owner key":"Install and enroll","install");
                add(2,"Boot once",profile.Permanent?"try":"boot");
                add(3,profile.Permanent?"Verify and activate":"Verify shutdown",profile.Permanent?"activate":"verify");
                if(profile.Permanent) {
                    add(4,"Check startup","inspect");
                    add(5,"Verify trial only","verify");
                }
                Brand.Button(f,"Recovery options",398,499,222,delegate {action="advanced"; f.Close();},Brand.Style.Link);
            }
            Brand.Dismiss(f,"Close");
            f.ShowDialog();
        }
        return action=="advanced"?ActionFor(profile,true):action;
    }
    static void Execute(BootProfile profile,string action) {
        if(action==null)throw new OperationCanceledException();
        if(profile.Native!=null && profile.Native.RecoveryId!=Guid.Empty && (action=="boot" || action=="install")) {
            OwnerTrial.RequireConsole();
            using(var form=MintSession.RecoveryConsent(profile.Native.RecoveryId,action=="install","Linux"))
                if(form.ShowDialog()!=DialogResult.OK)throw new OperationCanceledException();
            OwnerTrial.RequireConsole();
        } else if(action=="boot" && profile.Native!=null && !Brand.Ask("Boot once with Secure Boot?",
            "Save your work. Unsplit will add the signed startup files and request one restart. Windows stays first.",
            "Boot once",false,profile.Encrypted?
            "Experimental. The signed Linux system will have access to all of C:. Confirm you have a verified recovery copy and the registered startup USB. The TPM will be paired for future restarts.":
            "Linux will have access to all of C:. Continue only with a reviewed installation."))throw new OperationCanceledException();
        if(action=="activate") {
            profile.Use("verify");
            if(!Brand.Ask("Use the signed menu every time?",
                "Both shutdown records match. Continue only if you reached the Linux desktop or login screen and restarted normally. Windows Boot Manager stays available.",
                "Activate"))throw new OperationCanceledException();
            TakeMessages();
        } else if(action=="windows" && !Brand.Ask("Restore Windows first?",
            "Remove the matching signed menu from the boot order and keep Linux installed.","Restore Windows"))throw new OperationCanceledException();
        if(action=="try" && !Brand.Ask("Test the signed menu",
            "This changes one restart. After Linux starts, restart normally into Windows and choose Verify and activate. If you already tested it, cancel and activate instead.",
            "Queue one restart"))throw new OperationCanceledException();
        OwnerTrial.RequireConsole();
        profile.Use(action);
        string report=TakeMessages();
        Brand.Ask("Signed startup",report.Length==0?"The checks passed.":report,null);
    }
    internal static int Run(bool import,string pairedToken=null) {
        try {
            OwnerTrial.RequireConsole();
            using(var mutex=new System.Threading.Mutex(false,@"Global\UnsplitMigration")) {
                try { NativeImage.Check(mutex.WaitOne(0),"Another Unsplit operation is running."); }
                catch(AbandonedMutexException) { }
                try {
                    if(import)Import();
                    else {
                        if(pairedToken!=null)Planner.CheckPairedMint(pairedToken);
                        var profile=Select(pairedToken);
                        NativeImage.Check(pairedToken==null || profile.PairedToken==pairedToken,
                            "The startup profile does not match this installation.");
                        Execute(profile,ActionFor(profile,false));
                    }
                } finally {mutex.ReleaseMutex();}
            }
            return 0;
        } catch(OperationCanceledException) { return 2; }
        catch(Exception ex) {
            Brand.Ask("Signed startup stopped",ex.Message+"\n\nKeep your records. If needed, choose Windows Boot Manager directly in firmware.",null);
            return 1;
        } finally { messages.Clear(); }
    }
}
