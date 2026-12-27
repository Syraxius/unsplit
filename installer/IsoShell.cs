#if NATIVE_ISO
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;
using Style = Brand.Style;

sealed partial class Planner {
    readonly List<Brand.ActionButton> navigation=new List<Brand.ActionButton>();
    bool temporaryAccess;
    string chosenIso="",expectedHash="";
    int diskGiB=32;

    void ConfigureRail() {
        banner.BackColor=Brand.Dark;
        banner.SetBounds(0,0,216,660);
        Controls.Add(banner);
        banner.Paint+=delegate(object s,PaintEventArgs e){ Brand.Logo(e.Graphics,24,28,36); };
        Brand.Text(banner,"Unsplit",70,18,142,54,25,true,Brand.White);
        Brand.Block(banner,24,92,168,1,Brand.Hex(0x274056));
        var labels=NativeSetup.RestartOnly?new[]{"Get started","Installed OSes"}:new[]{"Get started","Installed OSes","Boot menu"};
        var icons=new[]{"home","saved","boot","secure"};
#if SIGNED_PROFILES
        labels=labels.Concat(new[]{"Secure Boot"}).ToArray();
#endif
        for(int i=0;i<labels.Length;i++) {
            var index=i;
            navigation.Add(Brand.Button(banner,labels[i],14,117+i*53,188,delegate {
                if (busy || transfer!=null) return;
                temporaryAccess=false;
#if SIGNED_PROFILES
                if(index==navigation.Count-1) { SecurePage(); return; }
#endif
                switch(index) {
                    case 0: Home(); break;
                    case 1: Library(); break;
                    case 2: BootPage(); break;
                }
            },Style.Menu,icons[i],46));
        }
        Brand.Text(banner,NativeSetup.RestartOnly?"Restart from Windows":Brand.Release,24,616,184,25,12,false,Brand.Hex(0xa2b7cc));
    }
    void SetSection(int section) {
        for(int i=0;i<navigation.Count;i++) {
            var b=navigation[i];
            b.Looks=i==section?Style.Selected:Style.Menu;
            b.Invalidate();
        }
    }
    void StartPage(int section,string title,string caption,bool osName=false) {
        page.SuspendLayout();
        while (page.Controls.Count>0) page.Controls[0].Dispose();
        page.SetBounds(216,0,824,660);
        SetSection(section);
        AutoScrollPosition=Point.Empty;
        Brand.Text(page,title,34,28,756,48,29,true);
        if(caption!="") {
            var subtitle=Brand.Text(page,caption,35,82,752,46,15,false,Brand.Muted);
            subtitle.TextAlign=ContentAlignment.TopLeft;
            if(osName)Brand.FitName(subtitle);
        }
        page.ResumeLayout();
    }
    const int ContentTop=136, FooterTop=568, ActionTop=592, ActionRight=788, PrimaryWidth=224;
    Panel Surface(int y,int height) { return Brand.Block(page,36,y,752,height,Brand.White,true); }
    void Divider() { Brand.Block(page,36,FooterTop,752,1,Brand.Rule); }
    void FooterAction(string name,int x,int width,EventHandler fn,Style style=Style.Normal,string icon=null) {
        Brand.Button(page,name,x,ActionTop,width,fn,style,icon);
    }
    Brand.ActionButton Forward(string name,EventHandler fn,string icon=null) {
        return Brand.Button(page,name,ActionRight-PrimaryWidth,ActionTop,PrimaryWidth,fn,Style.Primary,icon);
    }
    void Footer(string name,EventHandler goBack) {
        Divider();
        FooterAction(name,36,170,goBack);
    }
    void Note(Control parent,int y,string title,string message) {
        int margin=parent==page?36:20;
        int width=parent.ClientSize.Width-2*margin;
        Brand.Text(parent,title,margin,y,width,24,16,true);
        Brand.Text(parent,message,margin,y+32,width,56,14,false,Brand.Muted).TextAlign=ContentAlignment.TopLeft;
    }

    // Vector artwork stays crisp when the window is redrawn. It has no
    // external fonts, raster effects or bundled third-party dependencies.
    static void Drive(Graphics g,int left,int top) {
        var state=g.Save();
        g.SmoothingMode=SmoothingMode.AntiAlias;
        g.TranslateTransform(left,top);
        using(var grid=new Pen(Brand.Hex(0x264058),1)){
            for(int i=-4;i<7;i++){
                g.DrawLine(grid,-10,52+i*32,345,205+i*32);
                g.DrawLine(grid,-10,205+i*32,345,52+i*32);
            }
        }
        for(int i=1;i>=0;i--) {
            int y=50+i*42;
            var face=new[]{new Point(44,y+51),new Point(165,y),new Point(286,y+51),new Point(165,y+103)};
            var wall=new[]{face[0],face[3],face[2],new Point(286,y+70),new Point(165,y+122),new Point(44,y+70)};
            using(var b=new SolidBrush(Brand.Hex(i==0?0x137c77:0x264963)))g.FillPolygon(b,wall);
            using(var b=new LinearGradientBrush(new Point(50,y),new Point(265,y+85),
                Brand.Hex(i==0?0x9bffe1:0x5c98b3),Brand.Hex(i==0?0x29cca9:0x1b415a)))g.FillPolygon(b,face);
            using(var p=new Pen(i==0?Brand.Hex(0xaaffed):Brand.Hex(0x74a9c2),1.3f)){
                g.DrawPolygon(p,face);g.DrawPolygon(p,wall);g.DrawLine(p,165,y+103,165,y+122);
            }
            using(var p=new Pen(Brand.Bright,3)) {
                p.StartCap=p.EndCap=LineCap.Round;
                g.DrawLine(p,240,y+81,265,y+70);
            }
            using(var b=new SolidBrush(Brand.White)) g.FillEllipse(b,60,y+66,5,5);
        }
        using(var rim=new SolidBrush(Brand.Hex(0xa8beed)))g.FillEllipse(rim,87,31,156,72);
        using(var grad=new LinearGradientBrush(new Point(100,23),new Point(219,98),Brand.White,Brand.Hex(0xd7d5fa)))
            g.FillEllipse(grad,87,26,156,72);
        using(var wedge=new SolidBrush(Brand.Hex(0xb4dcd8))) {
            g.FillPie(wedge,87,26,156,72,24,26);g.FillPie(wedge,87,26,156,72,204,26);
        }
        using(var p=new Pen(Brand.Hex(0x889fcc),1.2f))g.DrawEllipse(p,137,49,56,26);
        using(var b=new SolidBrush(Brand.Hex(0x147d73)))g.FillEllipse(b,152,56,26,12);
        g.Restore(state);
    }
    void Welcome() {
        temporaryAccess=false;
        StartPage(0,"Getting started","Choose an ISO or migrate an existing Linux partition to begin.");
        var hero=Brand.Block(page,36,ContentTop,752,222,Brand.Hex(0x132b43));
        hero.Paint+=delegate(object s,PaintEventArgs e) {Drive(e.Graphics,417,-3);};
        Brand.Text(hero,"Clean install from an ISO",28,44,400,38,24,true,Brand.White);
        Brand.Text(hero,"Drop an ISO here or choose a file on C:.\nUse a trusted x86-64 image that supports\noffline installation.",29,101,398,90,15,false,Brand.Hex(0xd4e4f0)).TextAlign=ContentAlignment.TopLeft;
        foreach(Control item in hero.Controls.Cast<Control>().Concat(new[]{hero})) {
            item.AllowDrop=true;
            item.DragEnter+=delegate(object s,DragEventArgs e){
                e.Effect=e.Data.GetDataPresent(DataFormats.FileDrop)?DragDropEffects.Copy:DragDropEffects.None;
            };
            item.DragDrop+=delegate(object s,DragEventArgs e){
                var files=e.Data.GetData(DataFormats.FileDrop) as string[];
                if(files!=null && files.Length==1) SelectMedia(files[0]);
            };
        }
        Brand.Text(page,"What happens next",35,386,650,38,19,true);
        var names=new[]{"Install","Verify","Activate"};
        var hints=new[]{"Use the setup wizard or copy your existing Linux system.",
            "Boot Linux once, sign in and check that it works.",
            "Add Linux to the boot menu to run it natively on this PC."};
        if(NativeSetup.RestartOnly) {
            names[2]="Switch again";
            hints[2]="Start each Linux session from Installed OSes in Windows.";
        }
        for(int i=0;i<3;i++) {
            int x=36+i*256;
            Brand.Text(page,"0"+(i+1),x,439,32,29,14,true,Brand.Teal);
            Brand.Text(page,names[i],x+33,439,205,29,15,true);
            Brand.Text(page,hints[i],x,475,242,83,14,false,Brand.Muted).TextAlign=ContentAlignment.TopLeft;
        }
        Divider();

        FooterAction("Browse DistroWatch",36,206,delegate{
            try { System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("https://distrowatch.com/"){ UseShellExecute=true }); }
            catch(Exception) { Brand.Ask("Open DistroWatch","Visit https://distrowatch.com/ in your browser. Download your ISO from the distribution’s official site.",null); }
        },Style.Link);
        FooterAction("Migrate existing Linux",312,236,delegate{Migrate();});
        Forward("Choose ISO",delegate{ PickIso(); },"folder");
    }
    void PickIso() {
        using(var dlg=new OpenFileDialog {Title="Choose a Linux installer",Filter="Linux ISO (*.iso)|*.iso"})
            if(dlg.ShowDialog(this)==DialogResult.OK) SelectMedia(dlg.FileName);
    }
    long isoBytes;
    string pinnedHash="";
    static string CatalogHash(string name) {
        using(var pins=System.Reflection.Assembly.GetExecutingAssembly().GetManifestResourceStream("checksums"))
        using(var reader=new StreamReader(pins)) {
            string row;
            while((row=reader.ReadLine())!=null) {
                var pair=row.Split(' ');
                if(String.Equals(pair[0],name,StringComparison.OrdinalIgnoreCase)) return pair[1];
            }
        }
        return "";
    }
    static string Fingerprint(string file,System.Threading.CancellationToken stop,IProgress<int> progress) {
        using(var f=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.Read,1024*1024,FileOptions.SequentialScan))
        using(var hash=System.Security.Cryptography.SHA256.Create()) {
            long length=f.Length;
            if(length<(1L<<20)||length>(16L<<30)) throw new InvalidDataException("Choose an ISO between 1 MiB and 16 GiB.");
            byte[] buffer=new byte[1024*1024];
            int previous=-1;
            int n;
            while((n=f.Read(buffer,0,buffer.Length))>0) {
                stop.ThrowIfCancellationRequested();
                hash.TransformBlock(buffer,0,n,buffer,0);
                int done=(int)(100*f.Position/length);
                if(previous!=done) progress.Report(previous=done);
            }
            hash.TransformFinalBlock(buffer,0,0);
            return BitConverter.ToString(hash.Hash).Replace("-","").ToLowerInvariant();
        }
    }
    async void SelectMedia(string file) {
        if(busy||transfer!=null)return;
        temporaryAccess=false;
        chosenIso=expectedHash=pinnedHash="";
        isoBytes=0;
        diskGiB=32;
        if(!file.StartsWith(@"C:\",StringComparison.OrdinalIgnoreCase) ||
            !String.Equals(Path.GetExtension(file),".iso",StringComparison.OrdinalIgnoreCase) || !File.Exists(file)) {
            Brand.Ask("Choose a local ISO","Choose a single ISO saved on your Windows drive (C:).",null);
            return;
        }
        chosenIso=file;
        pinnedHash=CatalogHash(Path.GetFileName(file));
        transfer=new System.Threading.CancellationTokenSource();
        var token=transfer.Token;
        var bar=ReadingPage();
        var progress=new Progress<int>(v=>{if(!bar.IsDisposed) bar.Value=v;});
        string problem="";
        bool cancelled=false;
        try {
            if((File.GetAttributes(file)&(FileAttributes.ReparsePoint|FileAttributes.Directory))!=0)
                throw new InvalidDataException("Choose a regular local file on C:.");
            isoBytes=new FileInfo(file).Length;
            expectedHash=await Task.Run(()=>Fingerprint(file,token,progress));
            cancelled=token.IsCancellationRequested;
        } catch(OperationCanceledException) {cancelled=true;}
          catch(InvalidDataException ex) {problem=ex.Message;}
          catch(Exception) {problem="Unsplit couldn’t read the file. Check access and choose a local ISO again.";}
        finally {transfer.Dispose();transfer=null;}
        if(cancelled) {isoBytes=0;Home();return;}
        ConfigureIso(problem);
    }
    ProgressBar ReadingPage() {
        StartPage(0,"Checking your ISO","Unsplit calculates the SHA-256 checksum on this PC. Your file stays here.");
        var p=Surface(ContentTop,148);
        Brand.Text(p,Path.GetFileName(chosenIso),20,17,704,40,16,true).AutoEllipsis=true;
        var bar=new ProgressBar();
        bar.SetBounds(21,74,710,12);p.Controls.Add(bar);
        Brand.Text(p,"Large files can take a moment.",19,98,705,43,14,false,Brand.Muted);
        Footer("Cancel",delegate{if(transfer!=null)transfer.Cancel();});
        return bar;
    }
    bool Advanced(bool allowSize) {
        using(var f=Brand.Window("Advanced options",allowSize?485:350)) {
            NumericUpDown size=null;
            int y=142;
            if(allowSize) {
                Brand.Text(f,"Setup disk size",30,y,220,39,16,true);
                size=new NumericUpDown {Minimum=16,Maximum=128,Value=diskGiB,Font=Brand.Face(16),AccessibleName="Setup disk size in GiB"};
                size.SetBounds(452,y+4,102,33);f.Controls.Add(size);
                Brand.Text(f,"GiB",567,y,52,39);
                var estimate=Brand.Text(f,"",30,y+44,590,70,14,false,Brand.Muted);
                estimate.TextAlign=ContentAlignment.TopLeft;
                Action refresh=delegate {
                    int n=(int)size.Value;
                    estimate.Text="This size is for setup. Linux grows on first native boot. Allow "+(44+n)+" GiB plus the ISO to install. Native preparation needs "+(43+2*n)+" GiB free on C: plus space in WSL.";
                };
                size.ValueChanged+=delegate{refresh();};refresh();
                Brand.Block(f,30,y+126,590,1,Brand.Rule);
                y+=147;
            }
            var grant=new CheckBox{Text="Request temporary KVM access for the next operation",Font=Brand.Face(14,true),Checked=temporaryAccess};
            grant.ForeColor=Brand.Ink;
            grant.SetBounds(30,y,590,38);f.Controls.Add(grant);
            Brand.Paragraph(f,"Leave this off for automatic detection. Use it only if Ubuntu denies access to virtualization. WSL starts a helper as root, then continues as your regular user. No account permissions are changed.",30,y+44,590,14,Brand.Muted);
            Brand.Button(f,"Apply",450,f.ClientSize.Height-63,170,null,Style.Primary).DialogResult=DialogResult.OK;
            Brand.Dismiss(f);
            if(f.ShowDialog()!=DialogResult.OK)return false;
            if(allowSize)diskGiB=(int)size.Value;
            temporaryAccess=grant.Checked;
            return true;
        }
    }
    static bool RequestAccess() {
        return Brand.Ask("Allow virtualization this time?",
            "Ubuntu needs permission to create a temporary virtualized environment. Unsplit can use a WSL root helper to grant this process access, then run as your regular user.\n\nThis applies to one operation. Your account and device permissions stay the same.","Allow once");
    }
    void ConfigureIso(string problem="") {
        StartPage(0,"Review your ISO","Your distribution’s setup wizard will see one blank disk. Your physical drives stay separate.");
        bool mismatch=pinnedHash!="" && pinnedHash!=expectedHash;
        bool ready=problem=="" && !mismatch && Regex.IsMatch(expectedHash,@"\A[a-f0-9]{64}\z");
        var p=Surface(ContentTop,248);
        Brand.Text(p,"Installation media",19,12,360,26,13,true,Brand.Muted);
        Brand.Text(p,Path.GetFileName(chosenIso),19,40,536,33,16,true).AutoEllipsis=true;
        Brand.Button(p,"Change ISO",571,19,158,delegate{PickIso();});
        Brand.Block(p,20,86,711,1,Brand.Rule);
        Brand.Text(p,"SHA-256",19,99,143,32,14,true);
        string caption=problem!=""?"Couldn’t read this ISO":mismatch?"Checksum mismatch":pinnedHash!=""?"Matches the Unsplit catalog":"";
        Brand.Text(p,caption,164,99,423,32,14,true,!ready?Brand.Rust:pinnedHash!=""?Brand.Teal:Brand.Muted);
        var hash=Brand.Field(p,20,140,712,expectedHash,"Calculated SHA-256",true);
        var copy=Brand.Button(p,"Copy",628,97,102,null,Style.Link,null,34);
        copy.Enabled=expectedHash!="";
        copy.Click+=delegate{
            try {Clipboard.SetText(expectedHash);copy.Text="Copied";}
            catch(System.Runtime.InteropServices.ExternalException) {hash.Focus();hash.SelectAll();}
        };
        string help=problem!=""?problem:mismatch?"The checksum differs from the catalog entry for this filename. Get a fresh copy from the publisher.":
            pinnedHash!=""?"You can continue with this ISO.":
            "Compare this value with the SHA-256 on your distribution’s website before continuing.";
        Brand.Text(p,help,20,195,712,44,14,false,ready?Brand.Muted:Brand.Rust).TextAlign=ContentAlignment.TopLeft;
        Note(page,416,"Space needed","Allow "+(diskGiB+44)+" GiB plus the ISO for setup.");
        Footer("Back",delegate{Home();});
        FooterAction("Advanced",380,168,delegate{if(Advanced(true))ConfigureIso(problem);},Style.Link);
        Forward("Continue",delegate{Requirements();}).Enabled=ready;
    }

    void Working(bool active) {
        busy=active;
        foreach(var button in navigation)button.Enabled=!active;
    }
    sealed class Entry {
        public readonly string Key,Title,Hash;
        public readonly int Size;
        public bool Import {get {return Key.StartsWith("import-",StringComparison.Ordinal);}}
        public bool Native {get {return Key.StartsWith("os-",StringComparison.Ordinal);}}
        public bool Paired {get {return Key.StartsWith("mint-",StringComparison.Ordinal);}}
        public string Token {get {return Key.Substring(Key.IndexOf('-')+1);}}
        // Only for grouping rows. Administrative operations always recheck
        // the requested slot or source independently of this association.
        public string Tag {get {return MigrationKit.Hash(System.Text.Encoding.ASCII.GetBytes(Key+" "+Hash));}}
        Entry(string[] fields,int size) {
            Key=fields[0];Title=fields[1];Size=size;Hash=fields[3];
        }
#if SIGNED_PROFILES
        // The original paired Mint layout predates "listing". Read only the
        // public completion record and directory metadata. Standard users
        // must never need permission to open the protected Linux image.
        public static Entry PairedMint(string folder) {
            const string prefix="Unsplit-";
            var dir=new DirectoryInfo(folder);
            if(!dir.Name.StartsWith(prefix,StringComparison.Ordinal))return null;
            string token=dir.Name.Substring(prefix.Length);
            if(!BootProfile.ValidDigest(token) || !MigrationKit.Exists(folder) ||
                !MigrationKit.Matches(Path.Combine(folder,"complete"),token+"\n"))return null;
            var image=dir.EnumerateFiles("mint.ext4").SingleOrDefault(f=>f.Name=="mint.ext4");
            if(image==null || (image.Attributes & (FileAttributes.ReparsePoint|FileAttributes.Directory))!=0 ||
                image.Length!=MintImageAccess.ImageSize)return null;
            return new Entry(new[]{"mint-"+token,"Linux Mint 22.3 Zena","",token},(int)(image.Length/LinuxUsage.GiB));
        }
#endif
        public static Entry Parse(string row) {
            var fields=row.TrimEnd('\r').Split('\t');
            int size;
            if(fields.Length!=4 || !Regex.IsMatch(fields[0],@"\A(vm-[a-z0-9_]{8}|(?:os|import)-[a-f0-9]{32})\z") ||
               !Regex.IsMatch(fields[1],@"\A[A-Za-z0-9 ._()+-]{1,56}\z") || fields[1].Trim()!=fields[1] ||
               fields[1]=="" || !int.TryParse(fields[2],out size) || size<16 || size>128 ||
               !Regex.IsMatch(fields[3],@"\A[a-f0-9]{64}\z"))return null;
            return new Entry(fields,size);
        }
    }
    static List<Entry> Installed(out string warning) {
        warning="";
        var rows=new List<Entry>();
#if SIGNED_PROFILES
        try {
            foreach(string folder in Directory.EnumerateDirectories(@"C:\","Unsplit-*")) {
                try {
                    var mint=Entry.PairedMint(folder);
                    if(mint!=null)rows.Add(mint);
                } catch(UnauthorizedAccessException) { } catch(IOException) { } catch(InvalidDataException) { }
            }
        } catch(IOException) {warning="Windows could not list all your installations.";}
          catch(UnauthorizedAccessException) {warning="Windows could not list all your installations.";}
#endif
        foreach(string prefix in new[]{"UnsplitOS-","UnsplitImport-"}) {
            try {
                foreach(var folder in Directory.EnumerateDirectories(@"C:\",prefix+"*")) {
                    var token=Path.GetFileName(folder).Substring(prefix.Length);
                    if(!Regex.IsMatch(token,@"\A[a-f0-9]{32}\z"))continue;
                    var file=folder+@"\listing";
                    try {
                        if(!MigrationKit.Exists(folder) || !MigrationKit.Exists(file) || new FileInfo(file).Length>256)continue;
                        var parsed=Entry.Parse((prefix=="UnsplitOS-"?"os-":"import-")+token+"\t"+File.ReadAllText(file));
                        if(parsed!=null)rows.Add(parsed);
                    } catch(UnauthorizedAccessException) { } catch(IOException) { }
                }
            } catch(Exception) {warning="Windows could not list all your installations.";}
        }
        try {
            foreach(string row in RunVm("--inventory",false).Split('\n')) {
                var fields=row.TrimEnd('\r').Split('\t');
                if(fields.Length!=4 || !Regex.IsMatch(fields[0],@"\Avm-[a-z0-9_]{8}\z"))continue;
                var parsed=Entry.Parse(String.Join("\t",fields[0],fields[2],fields[1],fields[3]));
                if(parsed!=null)rows.Add(parsed);
            }
        } catch(Exception) {if(warning=="" && rows.Count==0)warning="To see unfinished installations, open Ubuntu in WSL 2 and refresh.";}
        return rows;
    }
    async void Library(string focus="",string status="") {
        temporaryAccess=false;
        StartPage(1,"Installed OSes","Looking for your Linux installations…");
        Working(true);
        string warning="";
        List<Entry> items;
        try { items=await Task.Run(()=>Installed(out warning)); }
        finally {Working(false);}
        var selected=items.FirstOrDefault(row=>row.Key==focus);
        if(selected!=null)Detail(selected,status);
        else SavedPage(items,focus!=""?"Installation not found. "+warning:warning!=""?warning:status);
    }
    void SavedPage(List<Entry> items,string status,bool showSources=false) {
        var tags=new HashSet<string>(items.Where(x=>x.Native).Select(x=>x.Hash));
        var retained=items.Where(x=>!x.Native && !x.Paired && tags.Contains(x.Tag)).ToList();
        var shown=showSources?retained:items.Except(retained).ToList();
        StartPage(1,showSources?"Temporary files":"Installed OSes",showSources?"Review any setup files that Unsplit couldn’t remove automatically.":items.Count==0?"Your Linux installations will appear here.":"Choose a Linux installation to manage.");
        if(items.Count==0) {
            Note(Surface(ContentTop,120),22,"No installations yet","Use Get started to install from an ISO or migrate an existing Linux partition.");
        } else {
            var p=Surface(ContentTop,Math.Min(348,4+shown.Count*86));
            var list=new Panel {AutoScroll=true,BackColor=Brand.White};
            list.SetBounds(2,2,748,p.Height-4);p.Controls.Add(list);
            int y=0;
            foreach(var item in shown) {
                var row=Brand.Block(list,0,y,shown.Count>4?724:748,85,Brand.White);
                Brand.Text(row,item.Title,19,8,489,34,16,true).AutoEllipsis=true;
                string summary=showSources?"Temporary files":item.Paired?"Shared storage  ·  "+item.Size+" GiB image":item.Native?"Shared storage":"Finish setup";
                if(items.Count(x=>x.Title==item.Title)>1)summary+="  ·  "+item.Token.Substring(0,8);
                Brand.Text(row,summary,19,43,480,28,14,false,Brand.Muted);
                Brand.Button(row,showSources?"Review":"Manage OS",row.Width-182,21,164,delegate{if(showSources)SourceDetail(item);else Manage(item);});
                y+=86;
                if(y<shown.Count*86)Brand.Block(row,18,84,row.Width-36,1,Brand.Rule);
            }
        }
        Brand.Text(page,status,36,495,750,61,14,false,Brand.Muted);
        Footer(showSources?"Installed OSes":"Refresh",delegate{Library();});
        if(!showSources && retained.Count>0)FooterAction("Temporary files ("+retained.Count+")",548,240,delegate{SavedPage(items,"",true);},Style.Link);
    }
    void SourceDetail(Entry item) {
        StartPage(1,"Temporary files",item.Title+"  ·  "+item.Token.Substring(0,8),osName:true);
        Note(Surface(ContentTop,120),22,"Linux is already installed","Removing these files keeps your installed Linux system and its boot settings intact.");
        FooterAction("Remove files",564,224,delegate{DeleteSource(item,true);},Style.Danger);
        Footer("Installed OSes",delegate{Library();});
    }
    void Manage(Entry item) {
        if(item.Native)RunAdmin("--native-os "+item.Token,"Manage OS",false);
        else Detail(item,"");
    }
    void Detail(Entry item,string status) {
        StartPage(1,"Manage OS",item.Title,osName:true);
        var p=Surface(ContentTop,202);
#if SIGNED_PROFILES
        if(item.Paired) {
            Note(p,23,"Shared storage on C:",item.Size+" GiB is the size Linux sees. The image uses Windows disk space as it grows.");
            Note(p,111,"Signed startup","Use the startup profile for this installation to check the boot menu. If the menu already works, you can keep using it without enrolling again.");
            Footer("Installed OSes",delegate{Library();});
            Forward("Manage startup",delegate{RunAdmin("--paired-mint "+item.Token,"Manage startup",false);});
            return;
        }
#endif
        Note(p,23,"Boot Linux once","Check this PC, then restart to try Linux on your hardware.");
        if(NativeSetup.RestartOnly)Note(p,111,"Restart from Windows","Save your work first. Windows stays the default and keeps its power settings.");
        else Note(p,111,"Decide after you try it","Sign in and check your devices. Back in Windows, add Linux to the boot menu or delete it.");
        Brand.Text(page,status!=""?status:item.Import?"Your original Linux partition stays in place.":"",36,380,751,66,14,false,Brand.Muted);
        FooterAction("Delete OS",380,168,delegate{DeleteSource(item);},Style.Danger);
        Footer("Installed OSes",delegate{Library();});
        Forward("Check and prepare",delegate{Requirements(item);});
    }
    async void DeleteSource(Entry item,bool temporary=false) {
        if(busy||item.Native||item.Paired)return;
        if(item.Import){RunAdmin("--native-drop-import "+item.Token,"Delete OS",false);return;}
        if(!NativeSetup.ConfirmDelete(item.Title,temporary?"Permanently delete these temporary files? Installed systems will stay on this PC.":"Permanently delete this unfinished Linux installation and all its files?"))return;
        Working(true);page.Enabled=false;
        string status;
        try {
            var deleted=await Task.Run(()=>RunVm("--delete "+item.Key+" "+item.Hash,false));
            if(deleted!=item.Key)throw new IOException("Unexpected deletion response.");
            status=temporary?"Temporary files removed.":"Installation removed.";
        } catch(Exception ex){status=ex.Message;}
        finally {Working(false);page.Enabled=true;}
        Library("",status);
    }
    void InstallProgress() {
        StartPage(0,"Install Linux","Follow your distribution’s instructions in the installer window.");
        var p=Surface(ContentTop,256);
        Note(p,23,"Choose the blank disk","The installer only sees a temporary disk. Erasing it leaves your PC’s drives untouched.");
        Note(p,111,"Shut down when you’re done","Shut down from inside Linux. Leave Unsplit open to finish setup.");
        var bar=new ProgressBar {Style=ProgressBarStyle.Marquee,MarqueeAnimationSpeed=35,AccessibleName="In progress"};
        bar.SetBounds(20,222,712,9);p.Controls.Add(bar);
    }
    void BootProgress() {
        // Keep the checklist visible and disable actions until EFI readback finishes.
        foreach(Control control in page.Controls)if(control is Button)control.Enabled=false;
        page.Controls["requirementsStatus"].Text="Checking your Linux installation. This can take several minutes. Keep your PC plugged in.";
        var bar=new ProgressBar {Style=ProgressBarStyle.Marquee,MarqueeAnimationSpeed=35,AccessibleName="Getting Linux ready"};
        bar.SetBounds(36,538,750,8);page.Controls.Add(bar);
    }
    // A conversion refusal occurs before Windows receives a startup request.
    // Give the user a remedy for that step, without suggesting firmware repairs.
    static void ConversionAdvice(ref string detail,ref string next) {
        var match=Regex.Match(detail,@"\AConversion stopped at ([a-z-]+)\.");
        if(!match.Success)return;
        switch(match.Groups[1].Value) {
            case "partition-map": case "find-root": case "mount-layout":
                detail="Unsplit couldn’t find a supported Linux installation on this disk.";
                next="For a new installation, use one unencrypted ext4 partition for Linux. If you’re migrating, check that you selected the partition containing the system.";
                break;
            case "source-filesystem":
                detail="Unsplit couldn’t read the Linux filesystem safely.";
                next="Check the installation and shut Linux down normally before trying again. For a migration, use a clean, offline ext4 partition.";
                break;
            case "installed-system": case "kernel-discovery": case "early-drivers": case "initramfs": case "boot-export":
                detail="Unsplit couldn’t prepare the files Linux needs to start on this PC.";
                next="Check that your distribution uses systemd and includes a supported kernel and startup drivers. A different installation image may be needed.";
                break;
            case "install": case "close":
                detail="Unsplit couldn’t create and verify the Linux filesystem.";
                next="Check the free space on Windows and in Ubuntu on WSL 2. If this happens again, check the source filesystem before retrying.";
                break;
            default:
                detail="The temporary environment couldn’t prepare Linux.";
                next="Check the Ubuntu setup tools and virtualization permissions, then try again.";
                break;
        }
        detail+=" Your original installation is intact.";
    }
    void ErrorPage(string title,string detail,string next,EventHandler backTo) {
        ConversionAdvice(ref detail,ref next);
        StartPage(title=="Setup couldn’t start"?0:1,title,"");
        var p=Surface(109,224);
        Brand.Text(p,"What happened",20,18,708,38,16,true,Brand.Rust);
        var text=new TextBox {Text=detail,Multiline=true,ReadOnly=true,Font=Brand.Face(15),ForeColor=Brand.Ink,
            BackColor=Brand.White,BorderStyle=BorderStyle.None,AccessibleName="Error details"};
        text.SetBounds(21,68,710,133);p.Controls.Add(text);
        if(TextRenderer.MeasureText(detail,text.Font,new Size(690,Int32.MaxValue),
           TextFormatFlags.WordBreak|TextFormatFlags.NoPrefix).Height>120)text.ScrollBars=ScrollBars.Vertical;
        Brand.Text(page,"What to do next",36,362,740,32,16,true);
        Brand.Text(page,next,36,403,740,124,15,false,Brand.Muted).TextAlign=ContentAlignment.TopLeft;
        Footer("Back",backTo);
    }
    async void Execute(Entry item,bool signing=false) {
        if(busy || transfer!=null) return;
        bool native=item!=null;
        bool grant=temporaryAccess;
        temporaryAccess=false;
        Working(true);
        page.Enabled=false;
        UseWaitCursor=true;
        string folder="";
        try {
            if(!grant) {
                var status=await Task.Run(()=>RunVm("--kvm",false));
                if(status=="denied") {
                    UseWaitCursor=false;
                    if(!RequestAccess())return;
                    grant=true;
                } else if(status!="ok") {
                    throw new IOException(status=="root"?"Set a regular Ubuntu user as the default in WSL.":"Check virtualization in Ubuntu on WSL 2.");
                }
            }
            UseWaitCursor=false;
            page.Enabled=true;
            if(native) {
                BootProgress();
                var status=page.Controls["requirementsStatus"];
                var progress=new Progress<string>(message=>{
                    if(!status.IsDisposed)status.Text=message;
                });
                var ready=await Task.Run(()=>PrepareNative(item,grant,progress,signing));
#if SIGNED_PROFILES
                if(ready!=null && signing){SigningReady(ready.Image,ready.CleanupPending);return;}
#endif
                if(ready!=null)ResultPage(ready.Image.Title,RequestResume(ready.Image.Token),ready.CleanupPending);
                else Detail(item,"Preparation cancelled. You can try again later.");
            } else {
                InstallProgress();
                folder=await Task.Run(()=>StartIso(chosenIso,expectedHash,diskGiB,grant));
            }
        } catch(System.ComponentModel.Win32Exception ex) when (native && ex.NativeErrorCode==1223) {
            Detail(item,"Windows approval was cancelled. You can try again later.");
        } catch(Exception ex) {
            ErrorPage(native?"Native setup stopped":"Setup couldn’t start",ex.Message,
                native && NativeSetup.RestartOnly?"Use Windows Boot Manager and check Installed OSes before retrying.":
                native?"If a startup change was interrupted, use Windows Boot Manager. Review Boot menu before retrying.":
                "Check your ISO, available space and Ubuntu on WSL 2 before trying again.",
                delegate{ if(native)Detail(item,"");else ConfigureIso(); });
        } finally { page.Enabled=true;UseWaitCursor=false; Working(false); }
        if(folder!="")Library(folder);
    }
    static bool TrialId(string token) {return Regex.IsMatch(token,@"\A[a-f0-9]{32}\z");}
    static string ResumeCommand(string exe,string token) {
        if(!TrialId(token) || exe.IndexOfAny(new[]{'"','\r','\n'})>=0)return null;
        var command="\""+exe+"\" --resume-native "+token;
        return command.Length<=260?command:null;
    }
    static bool RequestResume(string token) {
        // Only the normal desktop registers the one-time reminder. It cannot
        // request elevation, choose a filesystem path or activate an OS.
        try {
            var command=ResumeCommand(Application.ExecutablePath,token);
            if(command==null)return false;
            using(var key=Microsoft.Win32.Registry.CurrentUser.CreateSubKey(
                    @"Software\Microsoft\Windows\CurrentVersion\RunOnce")) {
                key.SetValue("Unsplit.Resume",command,Microsoft.Win32.RegistryValueKind.String);
                return command.Equals(key.GetValue("Unsplit.Resume"));
            }
        } catch(Exception) {return false;}
    }
    static bool TrialReturned(string[] names) {
        return names.Contains("complete") && names.Contains("closed") &&
            !names.Any(n=>n.Equals("active09",StringComparison.OrdinalIgnoreCase) ||
                          n.Equals("restart.req",StringComparison.OrdinalIgnoreCase) ||
                          n.StartsWith("stop09-",StringComparison.OrdinalIgnoreCase));
    }
    void ResumeTrial(string token) {
        if(!TrialId(token))return;
        try {
            var folder=@"C:\UnsplitOS-"+token;
            var file=Path.Combine(folder,"listing");
            // Display only. The protected receipt, EFI pair, actual root,
            // slot visibility and UUID are verified again on explicit approval.
            if(!MigrationKit.Exists(folder) || !MigrationKit.Exists(file) || new FileInfo(file).Length>256)return;
            var item=Entry.Parse("os-"+token+"\t"+File.ReadAllText(file));
            if(item==null)return;
            bool returned=TrialReturned(Directory.GetFileSystemEntries(folder).Select(Path.GetFileName).ToArray());
            ReturnPage(item,returned);
        } catch(UnauthorizedAccessException) {Library();}
        catch(IOException) {Library();}
    }
    // The same control is used on each successful step. No timer survives
    // navigation. Respect the Windows preference for reduced animation.
    sealed class SuccessMark : Control {
        readonly Timer timer=new Timer {Interval=16};
        readonly System.Diagnostics.Stopwatch elapsed=new System.Diagnostics.Stopwatch();
        public SuccessMark() {
            DoubleBuffered=true;
            AccessibleName="Success";
            BackColor=Brand.White;
            Size=new Size(80,80);
            timer.Tick+=delegate{
                if(elapsed.ElapsedMilliseconds>=420)timer.Stop();
                Invalidate();
            };
        }
        protected override void OnHandleCreated(EventArgs e) {
            base.OnHandleCreated(e);
            if(SystemInformation.IsMenuAnimationEnabled && !SystemInformation.HighContrast) {
                elapsed.Restart();
                timer.Start();
            }
        }
        protected override void OnPaint(PaintEventArgs e) {
            float progress=timer.Enabled?Math.Min(1,elapsed.ElapsedMilliseconds/420f):1;
            var g=e.Graphics;
            g.SmoothingMode=SmoothingMode.AntiAlias;
            using(var fill=new SolidBrush(Brand.Soft))g.FillEllipse(fill,1,1,77,77);
            using(var pen=new Pen(Brand.Teal,5)) {
                pen.StartCap=pen.EndCap=LineCap.Round;
                float a=Math.Min(1,progress*3);
                g.DrawLine(pen,22,40,34-(1-a)*12,52-(1-a)*12);
                if(progress>1f/3) {
                    float b=(progress*3-1)/2;
                    g.DrawLine(pen,34,52,34+24*b,52-26*b);
                }
            }
        }
        protected override void Dispose(bool disposing) {
            if(disposing)timer.Dispose();
            base.Dispose(disposing);
        }
    }
    void Success(string headline,string message) {
        var p=Surface(ContentTop,206);
        var check=new SuccessMark {Left=336,Top=22};
        p.Controls.Add(check);
        Brand.Text(p,headline,20,112,712,36,19,true).TextAlign=ContentAlignment.MiddleCenter;
        Brand.Text(p,message,33,148,686,45,15,false,Brand.Muted).TextAlign=ContentAlignment.TopCenter;
    }
    void ReturnPage(Entry item,bool returned) {
        StartPage(1,returned?(NativeSetup.RestartOnly?"Back in Windows":"Ready to activate"):"Review your test boot",item.Title,osName:true);
        if(returned) {
            if(NativeSetup.RestartOnly) {
                Note(Surface(ContentTop,132),22,"Review your last boot",
                    "Windows remains your default. If you saw a shutdown error, check the image offline before retrying.");
                Forward("Installed OSes",delegate{Library();});
                return;
            }
            Success("Welcome back to Windows","If everything worked, activate Linux to choose it alongside Windows at startup.");
            Note(page,374,"You can decide later","Open Installed OSes to activate Linux later. Until then, it stays off the boot menu.");
            FooterAction("Delete OS",380,168,delegate{
                RunAdmin("--native-delete "+item.Token,"Delete OS",false,item);
            },Style.Danger);
            Forward("Activate",delegate{
                RunAdmin("--native-activate "+item.Token,"Activate Linux",false,item);
            });
        } else {
            Note(Surface(ContentTop,132),22,"We couldn’t confirm a clean shutdown",
                "If you skipped Linux, try Boot once again. If you saw a shutdown error, check the image offline before retrying.");
            Forward("Manage OS",delegate{Manage(item);});
        }
        Footer("Installed OSes",delegate{Library();});
    }

    void ActivationComplete(Entry item) {
        StartPage(1,"Linux is ready",item.Title,osName:true);
        Success("Added to your boot menu","Choose Windows or Linux when you start this PC.");
        Note(page,374,"Change your startup preferences","Use Boot menu to choose a default OS or adjust the countdown.");
        Divider();
        Forward("Done",delegate{Library();});
    }
    void ResultPage(string title,bool resume,bool cleanupPending) {
        StartPage(1,"Restart your computer now",title,osName:true);
        Success("Linux is ready to try",NativeSetup.RestartOnly?
            "Restart now. If you wait five minutes, shut down or hibernate, open Unsplit in Windows and try again.":
            "Save your work. Linux will start automatically on your next restart only.");
        Note(page,374,"After you sign in to Linux",resume || NativeSetup.RestartOnly?
            "Check your display, network and apps, then shut down normally. Sign in to Windows to continue.":
            "Check your devices and shut down normally. Return to Windows, open Unsplit and choose Installed OSes to activate Linux.");
        if(cleanupPending)Brand.Text(page,"Some setup files remain. After your test boot, check Installed OSes for temporary files.",39,480,744,58,14,false,Brand.Rust);
        Footer("Later",delegate{Library();});
        Forward("Restart now",delegate{
            try {
                var start=new System.Diagnostics.ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"shutdown.exe"),"/r /t 0") {
                    UseShellExecute=false, CreateNoWindow=true, WorkingDirectory=Environment.SystemDirectory
                };
                using(var proc=System.Diagnostics.Process.Start(start)) {
                    proc.WaitForExit();
                    if(proc.ExitCode!=0)throw new IOException();
                }
            } catch(Exception) {Brand.Ask("Restart from Windows","Save your work, then choose Restart from the Windows Start menu.",null);}
        });
    }
    void BootPage() {
#if SIGNED_PROFILES
        if(Equals(Microsoft.Win32.Registry.GetValue(
            @"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\SecureBoot\State",
            "UEFISecureBootEnabled",null),1)) { SignedMenuPage();return; }
#endif
        RunAdmin("--native-menu","Boot menu",true);
    }
    void Migrate() {
        RunAdmin("--native-import "+Guid.NewGuid().ToString("N"),"Migrate existing Linux",false);
    }
    void AdminPage(string title,string note,int section) {
        StartPage(section,title,note);
        var bar=new ProgressBar {Style=ProgressBarStyle.Marquee,MarqueeAnimationSpeed=35};
        bar.SetBounds(36,154,752,10);page.Controls.Add(bar);
    }
    async void RunAdmin(string args,string title,bool menu,Entry activating=null) {
        if(busy)return;
        bool import=args.StartsWith("--native-import ",StringComparison.Ordinal);
        Working(true);
        AdminPage(title,import?"Choose the Linux partition to copy. Keep this PC plugged in until the copy finishes.":"Checking your installations. Approve the Windows prompt to continue.",import?0:menu?2:1);
        int code;
        try {code=await Task.Run(()=>NativeSetup.Elevate(args));}
        catch(Exception) {code=2;}
        finally {Working(false);}
        if(args.StartsWith("--paired-mint ",StringComparison.Ordinal))
            Library("mint-"+args.Substring("--paired-mint ".Length));
        else if(activating!=null && code==0 && args.StartsWith("--native-delete ",StringComparison.Ordinal))
            Library("","Linux was removed.");
        else if(activating!=null && code==0)ActivationComplete(activating);
        else if(activating!=null && code==2)ResumeTrial(activating.Token);
        else if(code==NativeSetup.TrialQueued && args.StartsWith("--native-os ",StringComparison.Ordinal)) {
            var token=args.Substring("--native-os ".Length);
            ResultPage("Linux",RequestResume(token),false);
        } else if(import && code==0)Library("import-"+args.Substring(args.IndexOf(' ')+1),"Your original Linux partition stays in place.");
        else if(import){Home();}
        else if(menu) {
            StartPage(2,title,code==0?"Settings saved. Restart when you’re ready.":code==2?"No changes made.":"Check the Windows message for details.");
            Footer("Get started",delegate{Home();});
            Forward("Boot settings",delegate{BootPage();});
        } else Library("",code==0?"Changes saved.":"");
    }
}
#endif
