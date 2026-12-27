using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Windows.Forms;

// Compiled only by the verifier, never linked into the installer.
sealed partial class Planner
{
    [STAThread]
    internal static int TestWindows() {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        using (var app = new Planner()) return app.TestIsoScreens() ? 0 : 10;
    }

#if SIGNED_PROFILES
    bool TestPairedMint(Func<string,bool> enabled) {
        var token=new string('a',64);
        var root=Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N"));
        var dir=Directory.CreateDirectory(Path.Combine(root,"Unsplit-"+token)).FullName;
        try {
            var marker=Path.Combine(dir,"complete");
            var image=Path.Combine(dir,"mint.ext4");
            File.WriteAllText(marker,token+"\n");
            if(Entry.PairedMint(dir)!=null)return false;
            using(var f=File.Create(image))f.SetLength(1);
            if(Entry.PairedMint(dir)!=null)return false;
            // The verifier runs on a disposable sparse filesystem.
            if(Environment.OSVersion.Platform!=PlatformID.Unix)return true;
            using(var f=File.OpenWrite(image))f.SetLength(882L*LinuxUsage.GiB);
            File.WriteAllText(marker,new string('b',64)+"\n");
            if(Entry.PairedMint(dir)!=null)return false;
            File.WriteAllText(marker,token+"\n");
            Entry mint;
            using(var hold=File.Open(image,FileMode.Open,FileAccess.Read,FileShare.None))
                mint=Entry.PairedMint(dir);
            if(mint==null || !mint.Paired || mint.Native || mint.Import || mint.Token!=token || mint.Size!=882 ||
               Entry.Parse(mint.Key+"\tMint\t32\t"+token)!=null)return false;
            var native=Entry.Parse("os-"+new string('b',32)+"\tLinux\t32\t"+mint.Tag);
            SavedPage(new List<Entry>{native,mint},"");
            if(enabled("Temporary files (1)"))return false;
            Manage(mint);
            if(!enabled("Manage startup") || enabled("Delete OS") || enabled("Check and prepare"))return false;
            File.Delete(marker);
            return Entry.PairedMint(dir)==null;
        } finally {Directory.Delete(root,true);}
    }
#endif
    bool TestIsoScreens() {
        Func<string,bool> enabled=caption=>page.Controls.OfType<Button>().Any(b=>b.Text==caption&&b.Enabled);
        // Measure the painted icon and label together, independent of font metrics.
        var choose=page.Controls.OfType<Button>().Single(b=>b.Text=="Choose ISO");
        using(var bitmap=new System.Drawing.Bitmap(choose.Width,choose.Height)) {
            choose.DrawToBitmap(bitmap,choose.ClientRectangle);
            int left=bitmap.Width,right=-1;
            for(int x=1;x<bitmap.Width-1;++x)
                for(int y=4;y<bitmap.Height-4;++y)
                    if(bitmap.GetPixel(x,y).G<140) {
                        left=Math.Min(left,x);right=Math.Max(right,x);
                    }
            if(right-left<60 || Math.Abs(left-(bitmap.Width-1-right))>8)return false;
        }
#if SIGNED_PROFILES
        if(!TestPairedMint(enabled))return false;
        SignedMenuPage();
        if(navigation[2].Looks!=Brand.Style.Selected || !enabled("Manage startup") || !enabled("Secure Boot"))return false;
        SecurePage();
        if(navigation.Last().Text!="Secure Boot" || !enabled("Manage startup") || !enabled("Import profile"))return false;
        Home();
#endif
        const string tip="Free 10 more GiB before installation.";
        if(InstallerError("Unsplit: "+tip)!=tip ||
           InstallerError("Unsplit: "+tip+"\nTraceback").Contains("Traceback") ||
           InstallerError("Exception at C:\\private\\tmp").Contains("private"))return false;
        string detail="Conversion stopped at mount-layout. Check the Linux layout, filesystem and kernel. The original installation is intact.";
        string next="Review Boot menu.";
        ConversionAdvice(ref detail,ref next);
        if(!next.Contains("ext4") || next.Contains("Boot menu") || !detail.Contains("intact"))return false;
        detail="Interrupted startup change.";next="Review Boot menu.";
        ConversionAdvice(ref detail,ref next);
        if(next!="Review Boot menu.")return false;
        chosenIso=@"C:\test.iso";isoBytes=1<<20;
        expectedHash=new string('1',64);
        pinnedHash=CatalogHash("linuxmint-22.3-cinnamon-64bit.iso");
        if(pinnedHash!="a081ab202cfda17f6924128dbd2de8b63518ac0531bcfe3f1a1b88097c459bd4")return false;
        ConfigureIso();
        if(enabled("Continue"))return false;
        pinnedHash="";
        ConfigureIso();
        // The primary action stays put across wizard steps, even if the
        // next step adds a secondary or destructive action to the footer.
        Func<string,Button> button=caption=>page.Controls.OfType<Button>().Single(b=>b.Text==caption);
        if(!enabled("Continue"))return false;
        var primary=button("Continue").Bounds;
        if(primary.Right!=page.Width-36 || primary.Height!=42 || primary.Width!=224)return false;
        var item=Entry.Parse("vm-abcdefgh\tDebian 13\t32\t"+expectedHash);
        if(item==null || Entry.Parse("vm-bad\tLinux\t32\t"+expectedHash)!=null)return false;
        var five=Enumerable.Range(0,5).Select(i=>Entry.Parse("vm-abcdefg"+i+"\tDebian 13\t32\t"+expectedHash)).ToList();
        SavedPage(five,"",false);
        var scroll=page.Controls.OfType<Panel>().Single(c=>c.Top==ContentTop).Controls.OfType<Panel>().Single();
        if(!scroll.AutoScroll || scroll.Controls.Count!=5 || scroll.Controls.Cast<Control>().Max(c=>c.Bottom)<=scroll.Height)return false;
        SavedPage(new List<Entry>{item},"",false);
        if(page.Controls.OfType<Panel>().Single(c=>c.Top==ContentTop).Height!=90)return false;
        if(enabled("Temporary files (1)"))return false;
        var paired=Entry.Parse("os-"+new string('b',32)+"\tDebian 13\t32\t"+item.Tag);
        SavedPage(new List<Entry>{paired},"");
        if(enabled("Temporary files (1)"))return false;
        SavedPage(new List<Entry>{paired,item},"");
        if(!enabled("Temporary files (1)"))return false;
        Detail(item,"");
        if(!enabled("Check and prepare") || !enabled("Delete OS"))return false;
        if(button("Check and prepare").Bounds!=primary)return false;
        var deletion=button("Delete OS").Bounds;
        if(deletion.Right>=primary.Left || deletion.Top!=primary.Top)return false;
        var linux=Entry.Parse("os-"+new string('a',32)+"\tDebian 13\t32\t"+expectedHash);
        if(ResumeCommand(@"C:\Program Files\Unsplit\Unsplit.exe",linux.Token)!="\"C:\\Program Files\\Unsplit\\Unsplit.exe\" --resume-native "+linux.Token ||
           ResumeCommand("app.exe",linux.Token+" --native-menu")!=null || ResumeCommand(new string('x',230),linux.Token)!=null)return false;
        if(!TrialReturned(new[]{"complete","closed"}) || TrialReturned(new[]{"complete"}) ||
           TrialReturned(new[]{"complete","closed","RESTART.REQ"}) ||
           TrialReturned(new[]{"complete","closed","active09"}) || TrialReturned(new[]{"complete","closed","stop09-1"}))return false;
        // Simulate the administrator reply without touching disks or firmware.
        int calls=0;
        Func<bool> retire=delegate {calls++;return true;};
        if(CompletePreparation(null,2,retire)!=null)return false;
        try { CompletePreparation(null,1,retire);return false; }
        catch(IOException) { }
        if(!CompletePreparation(null,NativeSetup.CleanupPending,retire).CleanupPending || calls!=0)return false;
        if(CompletePreparation(null,0,retire).CleanupPending || calls!=1)return false;
        if(CompletePreparation(null,0,null).CleanupPending)return false;
        if(!CompletePreparation(null,0,()=>false).CleanupPending ||
           !CompletePreparation(null,0,delegate {throw new IOException();}).CleanupPending)return false;
        ReturnPage(linux,true);
        if(NativeSetup.RestartOnly) {
            if(enabled("Activate") || !enabled("Installed OSes") || navigation.Count!=2)return false;
        } else {
            if(!enabled("Activate") || !enabled("Delete OS"))return false;
            if(button("Activate").Bounds!=primary || button("Delete OS").Bounds!=deletion)return false;
        }
        ResultPage(linux.Title,true,false);
        if(button("Restart now").Bounds!=primary)return false;
        if(!enabled("Restart now") || !enabled("Later"))return false;
        if(!page.Controls.OfType<Label>().Any(label=>label.Text=="Restart your computer now"))return false;
        ActivationComplete(linux);
        if(!enabled("Done"))return false;
        ReturnPage(linux,false);
        if(enabled("Activate") || !enabled("Manage OS"))return false;
        string sample=Path.GetTempFileName();
        try {
            File.WriteAllBytes(sample,new byte[1048576]);
            if(Fingerprint(sample,System.Threading.CancellationToken.None,new Progress<int>())!=
                "30e14955ebf1352266dc2ff8067e68104607e750abb9d3b36582b8af909fcb58")return false;
            try {Fingerprint(sample,new System.Threading.CancellationToken(true),new Progress<int>());return false;}
            catch(OperationCanceledException) { }
        } finally { File.Delete(sample); }
        if(Probe.Read("ok 1 1 1 123")==null||Probe.Read("bad")!=null)return false;
        Checklist(Inventory.Sample(),"ok 1 1 1 123",true,null);
        if(enabled("Start installer"))return false;
        Checklist(Inventory.Sample(),"ok 1 1 1 999999999999",true,null);
        if(!enabled("Start installer"))return false;
        if(button("Start installer").Bounds!=primary)return false;
        var longest=Entry.Parse("vm-abcdefgh\t"+new string('W',56)+"\t32\t"+expectedHash);
        Checklist(Inventory.Sample(),"ok 1 1 1 999999999999",true,longest);
        var captionLabel=page.Controls.OfType<Label>().Single(c=>c.Text==longest.Title);
        if(captionLabel.GetPreferredSize(new System.Drawing.Size(captionLabel.Width,0)).Height>captionLabel.Font.Height+2 ||
           captionLabel.Bottom>ContentTop || button("Boot once").Bounds!=primary)return false;
        Checklist(Inventory.Sample(),"ok 1 1 1 999999999999",true,item);
        if(!enabled("Boot once"))return false;
        var pc=Inventory.Sample();
        pc.HibernationEnabled=true;
        Checklist(pc,"ok 1 1 1 999999999999",true,item);
        if(enabled("Boot once")!=(NativeSetup.RestartOnly || NativeSetup.PowerAware))return false;
        pc.SecureBoot="On";
        Checklist(pc,"ok 1 1 1 999999999999",true,item);
        if(enabled("Boot once"))return false;
#if SIGNED_PROFILES
        if(!enabled("Prepare to sign"))return false;
        pc.Encryption="BitLocker protected";
        pc.Admin=true;
        Checklist(pc,"ok 1 1 1 999999999999",true,item);
        if(enabled("Prepare to sign"))return false;
        pc.HasExternalKey=pc.ActiveTpm2=pc.UsesXts=pc.HasTpmProtector=pc.HasRecoveryPassword=true;
        Checklist(pc,"ok 1 1 1 999999999999",true,item);
        if(!enabled("Prepare to sign") || enabled("Boot once"))return false;
        pc.HasExternalKey=false;
        pc.WindowsSku=101;
        pc.RecoveryIds=new[]{Guid.NewGuid()};
        Checklist(pc,"ok 1 1 1 999999999999",true,item);
        if(!enabled("Prepare to sign") || enabled("Boot once"))return false;
        pc.RecoveryIds=new[]{Guid.NewGuid(),Guid.NewGuid()};
        Checklist(pc,"ok 1 1 1 999999999999",true,item);
        if(enabled("Prepare to sign"))return false;
#endif
        pc.SecureBoot="Off";
        pc.Encryption="BitLocker protected";
        pc.WindowsSku=101;
        Checklist(pc,"ok 1 1 1 999999999999",true,item);
        var encryptedNotice=page.Controls.OfType<Label>().Single(c=>c.Name=="requirementsStatus");
        if(enabled("Boot once") || !encryptedNotice.Text.Contains("Experimental") ||
           encryptedNotice.GetPreferredSize(new System.Drawing.Size(encryptedNotice.Width,0)).Height>encryptedNotice.Height)return false;
        Checklist(Inventory.Sample(),"ok 1 1 1 999999999999",true,item);
        Working(true);
        if(!banner.Enabled || navigation.Any(x=>x.Enabled))return false;
        BootProgress();
        Working(false);
        if(navigation.Any(x=>!x.Enabled))return false;
        if(enabled("Boot once") || !page.Controls.OfType<ProgressBar>().Any() ||
           !page.Controls.OfType<Label>().Any(x=>x.Text=="Native boot requirements"))return false;
        Checklist(null,"",false,item);
        return !enabled("Boot once");
    }
}

static class NativeUiTests
{
    [STAThread]
    static int Main() { return Planner.TestWindows(); }
}
