// Single-file bootstrapper for Windows Installer. Windows handles UAC and app removal.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Windows.Forms;

static class Setup
{
    // Only manage this exact installed build. Major upgrades are handled by
    // Windows Installer, which keeps preview and native product IDs separate.
    [DllImport("msi.dll", CharSet=CharSet.Unicode, ExactSpelling=true)]
    static extern int MsiQueryProductStateW(string productCode);

    static int RunInstaller(string operation,bool quiet) {
        var cmd=new ProcessStartInfo {
            FileName=Path.Combine(Environment.SystemDirectory,"msiexec.exe"),
            Arguments=operation+(quiet?" /qn":" /passive")+" /norestart",
            UseShellExecute=false,WorkingDirectory=Environment.SystemDirectory
        };
        using(var installer=Process.Start(cmd)) {
            installer.WaitForExit();
            return installer.ExitCode;
        }
    }

    static DialogResult Maintenance() {
        using(var f=Brand.Window("Manage Unsplit",360)) {
            var text=Brand.Paragraph(f,"Repair the app and its Start menu shortcut, or remove the app.",30,142,590);
            var panel=Brand.Block(f,30,text.Bottom+20,590,74,Brand.Page,true);
            var note=Brand.Paragraph(panel,"Both options keep your Linux systems, startup profiles and boot menu in place.",16,14,558,14,Brand.Muted);
            panel.Height=note.Bottom+14;
            f.ClientSize=new Size(650,panel.Bottom+30+84);
            Brand.Dismiss(f);
            int y=f.ClientSize.Height-63;
            Brand.Button(f,"Uninstall app",230,y,184,null,Brand.Style.Danger).DialogResult=DialogResult.No;
            Brand.Button(f,"Repair app",430,y,190,null,Brand.Style.Primary).DialogResult=DialogResult.Yes;
            return f.ShowDialog();
        }
    }

    static int Remove(bool quiet) {
        if(!quiet && !Brand.Ask("Uninstall Unsplit?","This removes the Windows app and its shortcut for everyone on this PC.",
            "Uninstall app",true,"Your Linux installations, startup profiles and boot menu will stay in place."))return 1602;
        int code=RunInstaller("/x "+Package.ProductCode,quiet);
        if(!quiet) {
            if(code==0)Brand.Ask("Unsplit was uninstalled","The Windows app was removed. Your Linux systems and startup settings are unchanged.",null);
            else if(code==3010)Brand.Ask("Restart required","Restart Windows when convenient to finish removing the app.",null);
            else if(code!=1602)Brand.Ask("Uninstall stopped","Windows Installer returned error "+code+". Close Unsplit and try again from Installed apps.",null);
        }
        return code;
    }

    static FileStream Extract(string path) {
        var file = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None);
        try {
            using (file) {
                using (var data = Assembly.GetExecutingAssembly().GetManifestResourceStream("Unsplit.msi"))
                    data.CopyTo(file);
                file.Flush(true);
            }
            // Keep a read-only handle open through msiexec, permitting shared reads only.
            file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
            using (var sha = SHA256.Create()) {
                var digest = BitConverter.ToString(sha.ComputeHash(file)).Replace("-","");
                if (!String.Equals(digest, Package.Hash, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Package mismatch.");
            }
            file.Position = 0;
            return file;
        } catch {
            file.Dispose();
            File.Delete(path);
            throw;
        }
    }

#if NATIVE_ISO
    static void Finish() {
        bool elevated;
        using(var me=System.Security.Principal.WindowsIdentity.GetCurrent())
            elevated=new System.Security.Principal.WindowsPrincipal(me).IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator);
        using(var f=Brand.Window("Unsplit is ready",330)) {
            Brand.Paragraph(f,"Your Unsplit management app is ready!"+(elevated?"\nOpen it from Start in your regular Windows session.":""),30,142,590);
            var launch=new CheckBox {Text="Open Unsplit after this window closes",Checked=!elevated,Enabled=!elevated,Font=Brand.Face(15,true)};
            launch.ForeColor=Brand.Ink;
            launch.SetBounds(30,194,590,40);f.Controls.Add(launch);
            Brand.Button(f,"Finish",450,f.ClientSize.Height-63,170,null,Brand.Style.Primary).DialogResult=DialogResult.OK;
            if(f.ShowDialog()!=DialogResult.OK || !launch.Checked || elevated)return;
        }
        try {
            string dir=Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
            Process.Start(new ProcessStartInfo(Path.Combine(dir,@"Unsplit\Unsplit.exe")) { UseShellExecute=false });
        } catch (Exception) { Brand.Ask("Unsplit is installed","Open Unsplit from the Start menu.",null); }
    }
#endif
    static bool Confirm(bool repair) {
#if NATIVE_ISO
        string name=repair?"Repair":"Install";
        return Brand.Ask(name+" Unsplit",repair?
            "Restore the Windows application and its Start menu shortcut. Your Linux installations and boot entries stay in place.":
            "This installs the Unsplit management app for Windows.\n\nUse it to install Linux alongside Windows without resizing partitions, or migrate an existing Linux installation.",
            name+" app",false,"Installing the app leaves your partitions and boot menu unchanged.\nUninstalling the app leaves Linux images and boot files in place.");
#else
        using (var screen = new Form { Text="Unsplit Setup", StartPosition=FormStartPosition.CenterScreen,
            ClientSize=new Size(576,364), FormBorderStyle=FormBorderStyle.FixedDialog,
            AutoScaleMode=AutoScaleMode.None, MaximizeBox=false, MinimizeBox=false,
            BackColor=Color.FromArgb(243,247,249), ForeColor=Color.FromArgb(18,35,55) })
        using (var copy = new Font("Segoe UI",10))
        using (var bold = new Font("Segoe UI",10,FontStyle.Bold))
        using (var title = new Font("Segoe UI",18,FontStyle.Bold)) {
            var accent = Color.FromArgb(87,226,194);
            string action = repair ? "Repair" : "Install";
            var header = new Label { Text="    Unsplit", BackColor=screen.ForeColor, ForeColor=accent,
                TextAlign=ContentAlignment.MiddleLeft,Font=title, Dock=DockStyle.Top, Height=66 };
            var prompt = new Label { Text=action + " the Windows preview", Font=bold,
                Location=new Point(28,90), Size=new Size(520,26) };
            var body = new Label { Font=copy, Location=new Point(28,127),Size=new Size(520,145),
#if PAIRED
                Text="Private migration build for one paired PC. Keep this installer private.\n\n" +
                    "Setup installs the Windows app. Open Unsplit and choose Migrate Mint to review changes before staging a boot.\n\n" +
                    "Removing this app leaves Mint and the bootloader in place. Use Manage Mint to remove either one separately." };
#else
                Text="Check available space, prepare Linux Mint media and inspect your existing Unsplit images.\n\n" +
                    "Setup adds the Windows app and a Start menu shortcut. You may see a Windows administrator prompt.\n\n" +
                    "No Linux installation, disk repartitioning or restart." };
#endif
            var ok = new Button { Text=action, DialogResult=DialogResult.OK, FlatStyle=FlatStyle.Flat,
                BackColor=accent, Font=bold, Location=new Point(380,288), Size=new Size(166,46) };
            ok.FlatAppearance.BorderColor=accent;
            var cancel = new Button { Text="Cancel", DialogResult=DialogResult.Cancel, FlatStyle=FlatStyle.Flat,
                BackColor=Color.White, Font=copy, Location=new Point(236,288), Size=new Size(132,46) };
            cancel.FlatAppearance.BorderColor=Color.LightGray;
            screen.Controls.AddRange(new Control[] {header, prompt, body, ok, cancel});
            screen.AcceptButton=ok; screen.CancelButton=cancel;
            return screen.ShowDialog() == DialogResult.OK;
        }
#endif
    }

    [STAThread]
    static int Main(string[] args) {
        if (args.Length == 1 && args[0] == "--extract") {
            using (Extract("Unsplit.msi")) return 0;
        }
        bool quiet=false,repair=false,remove=false;
        foreach (string arg in args) {
            switch(arg.ToLowerInvariant()) {
                case "/quiet": if(quiet)return 87; quiet=true; break;
                case "/repair": if(repair || remove)return 87; repair=true; break;
                case "/uninstall": if(remove || repair)return 87; remove=true; break;
                default: return 87;
            }
        }
        if(!quiet)Application.EnableVisualStyles();
        // Windows Installer records the MSI basename in the product source list.
        // A new basename on each launch makes SecureRepair reject the same bytes.
        string work = Path.Combine(Path.GetTempPath(), "Unsplit-" + Guid.NewGuid().ToString("N"));
        string path = Path.Combine(work, "Unsplit.msi");
        bool created = false;
        bool madeDirectory = false;
        try {
            if(!quiet || remove || repair) {
                bool installed=MsiQueryProductStateW(Package.ProductCode)==5;
                if(!installed && (remove || repair)) {
                    if(!quiet)Brand.Ask("This version is not installed","Open Installed apps in Windows to manage your current version of Unsplit.",null);
                    return 1605;
                }
                if(remove)return Remove(quiet);
                if(!quiet) {
                    if(installed && !repair) {
                        var choice=Maintenance();
                        if(choice==DialogResult.No)return Remove(false);
                        if(choice!=DialogResult.Yes)return 1602;
                        repair=true;
                    } else if(!Confirm(repair))return 1602;
                }
            }
            if (Directory.Exists(work)) throw new IOException("Temporary folder already exists.");
            Directory.CreateDirectory(work);
            madeDirectory = true;
            int exit;
            using (Extract(path)) {
                created = true;
                string appDir=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
#if NATIVE_ISO
                    "Unsplit");
#else
                    "Unsplit Planner");
#endif
                exit=RunInstaller("/i \""+path+"\" ARPINSTALLLOCATION=\""+appDir+"\""+
                    (repair?" REINSTALL=ALL REINSTALLMODE=amus":""),quiet);
            }
            if (!quiet) {
                string status = exit == 0 ? "Unsplit is installed. You can open it from the Start menu." :
                    exit == 3010 ? "Windows Installer requires a restart. Restart manually when convenient." :
                    exit == 1602 ? "Installation cancelled." : "Windows Installer returned error " + exit + ".";
                #if NATIVE_ISO
                if(exit==0 && !repair) Finish();
                else Brand.Ask(exit==0?"Repair complete":"Windows Installer",exit==0?"Unsplit is ready to use.":status,null);
#else
                MessageBox.Show(status, "Unsplit Setup");
#endif
            }
            return exit;
        } catch (Exception) {
            if (!quiet) Brand.Ask("Setup could not start","Check the download and try again. Setup could not verify the package or start Windows Installer.",null);
            return 1603;
        } finally {
            if (created) try { File.Delete(path); } catch (Exception) { }
            if (madeDirectory) try { Directory.Delete(work, false); } catch (Exception) { }
        }
    }
}
