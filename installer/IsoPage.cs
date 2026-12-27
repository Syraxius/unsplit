using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;

sealed partial class Planner
{
    // Never use root for the ISO reader, Python or the VM. When explicitly
    // selected, setpriv drops to the default WSL identity before the launcher
    // runs. No account, group membership or device permissions are edited.
    static string WslId(string option) {
        var start=new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"wsl.exe"),
            "-d Ubuntu --exec /usr/bin/id "+option) {
            UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true
        };
        using(var proc=Process.Start(start)) {
            var id=proc.StandardOutput.ReadToEnd().Trim();
            proc.WaitForExit();
            if(proc.ExitCode!=0 || !Regex.IsMatch(id,@"\A[1-9][0-9]{0,8}\z"))
                throw new IOException("Ubuntu WSL must have a non-root default user.");
            return id;
        }
    }

    // The ISO path is data. Never interpolate it into a shell or QEMU options.
    internal static string StartIso(string path, string sha, int size, bool temporaryKvm) {
        if (!Regex.IsMatch(path, @"\A[Cc]:\\") || !File.Exists(path) ||
            (File.GetAttributes(path) & (FileAttributes.ReparsePoint|FileAttributes.Directory)) != 0 ||
            !String.Equals(Path.GetExtension(path),".iso",StringComparison.OrdinalIgnoreCase))
            throw new IOException("Select a local, regular ISO file on C:.");
        if (!Regex.IsMatch(sha, @"\A[0-9a-f]{64}\z") || size<16 || size>128)
            throw new IOException("Check the expected SHA-256 and the disk size.");
        long required=((long)size+44)*1073741824 + new FileInfo(path).Length;
        if (new DriveInfo("C").AvailableFreeSpace < required)
            throw new IOException("Free more space on C: for the ISO copy, disk and 42 GiB reserve.");
        return RunVm("--windows "+Convert.ToBase64String(Encoding.UTF8.GetBytes(path))+
            " "+sha+" "+size,temporaryKvm);
    }

#if NATIVE_ISO
    static string InstallerError(string error) {
        var match=Regex.Match(error,@"\AUnsplit: ([A-Z][a-zA-Z0-9 ,.:()_-]{1,300})\z");
        return match.Success ? match.Groups[1].Value :
            "Check that Ubuntu starts in WSL 2 and try again.";
    }
#endif

    static string RunVm(string request, bool temporaryKvm, string resource="iso-vm.py") {
        using (var user=System.Security.Principal.WindowsIdentity.GetCurrent()) {
            if(new System.Security.Principal.WindowsPrincipal(user).IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator))
                throw new IOException("Open Unsplit normally from Start. Unsplit will ask for administrator access for boot changes.");
        }
        var launch = temporaryKvm
            ? "-d Ubuntu --user root --exec /usr/bin/setpriv --reuid="+WslId("-u")+
              " --regid="+WslId("-g")+" --groups=kvm --no-new-privs --reset-env /usr/bin/env DISPLAY=:0 "
            : "-d Ubuntu --exec ";
        var arguments = launch+"/usr/bin/python3 -IB - "+request;
        var start = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"wsl.exe"),arguments) {
            UseShellExecute=false, CreateNoWindow=true,RedirectStandardInput=true,
            RedirectStandardOutput=true,RedirectStandardError=true
        };
        using (var code=Assembly.GetExecutingAssembly().GetManifestResourceStream(resource))
        using (var proc=Process.Start(start)) {
            var stdout=proc.StandardOutput.ReadToEndAsync();
            var stderr=proc.StandardError.ReadToEndAsync();
            code.CopyTo(proc.StandardInput.BaseStream);
            proc.StandardInput.Close();
            if(request=="--probe" || request=="--kvm" || request=="--inventory") {
                if(!proc.WaitForExit(30000)) {
                    try { proc.Kill(); } catch (InvalidOperationException) { }
                    throw new IOException("Ubuntu took too long to respond. Open Ubuntu in WSL and try again.");
                }
            } else proc.WaitForExit();
            string output=stdout.Result.Trim(), error=stderr.Result.Trim();
            if((request=="--probe" || request=="--kvm") && proc.ExitCode==0 && output.Length<100) return output;
            if(request=="--inventory" && proc.ExitCode==0 && output.Length<100000) return output;
            string pattern=request.StartsWith("--native ",StringComparison.Ordinal) ? @"\A[a-f0-9]{64} [a-f0-9]{64}\z" :
                request.StartsWith("--partition ",StringComparison.Ordinal) ? @"\A[a-f0-9]{64}\z" : @"\Avm-[a-z0-9_]{8,32}\z";
            if (proc.ExitCode!=0 || !Regex.IsMatch(output,pattern))
            {
#if NATIVE_ISO
                throw new IOException(InstallerError(error));
#else
                throw new IOException(error.Length>0 && error.Length<400 ? error :
                    "Check Ubuntu on WSL 2 and the virtualization settings.");
#endif
            }
            return output;
        }
    }

#if NATIVE_ISO
    sealed class Prepared {
        public NativeImage Image;
        public bool CleanupPending;
    }
    static Prepared CompletePreparation(NativeImage image,int result,Func<bool> retireSetup) {
        if(result==2)return null;
        if(result!=0 && result!=NativeSetup.CleanupPending)
            throw new IOException("Setup stopped. Review Boot menu before retrying.");
        var ready=new Prepared {Image=image,CleanupPending=result==NativeSetup.CleanupPending};
        // Only retire the matching disk after Windows has verified the image
        // and read back the one-time boot request. Cleanup cannot undo a boot.
        if(result==0 && retireSetup!=null) {
            try { ready.CleanupPending=!retireSetup(); }
            catch(Exception) { ready.CleanupPending=true; }
        }
        return ready;
    }
    static Prepared PrepareNative(Entry item,bool temporaryKvm,IProgress<string> progress,bool signing=false) {
        if(item.Native)throw new IOException("Use Boot once for a prepared OS.");
        var ticket=Guid.NewGuid().ToString("N");
        string path=NativeSetup.Stage(ticket);
        NativeSetup.PrivateDir(path,true);
        Prepared completed=null;
        try {
            var encoded=Convert.ToBase64String(Encoding.UTF8.GetBytes(path));
            var request=item.Import?"--partition "+item.Token+" "+encoded+" "+item.Hash+" "+item.Size:
                "--native "+item.Key+" "+encoded+" "+item.Hash;
            var response=RunVm(request,temporaryKvm,signing?"iso-secure.py":NativeSetup.Converter).Split(' ');
            var image=NativeImage.Read(path);
            if(MigrationKit.Hash(image.Manifest)!=response[0] || image.Size!=item.Size*NativeImage.GiB ||
               (item.Import && image.Iso!=item.Hash))
                throw new IOException("The installation changed. Start again from Installed OSes.");
            progress.Report(signing?"Approve the Windows prompt to verify Linux and prepare the signing request.":
                "Approve the Windows prompt so Unsplit can verify Linux and set up the next restart.");
            var result=NativeSetup.Elevate((signing?"--native-sign":NativeSetup.StageAction)+" "+ticket+" "+response[0]+" "+item.Tag+" "+item.Key);
            // Migration snapshots belong to the administrator and are retired
            // by the elevated operation, never by the WSL launcher.
            if(result==0)progress.Report("Linux is ready. Finishing setup and clearing temporary files…");
            Func<bool> retire=null;
            if(!item.Import)
                retire=()=>RunVm("--finish "+item.Key+" "+item.Hash+" "+response[1],false)==item.Key;
            completed=CompletePreparation(image,result,retire);
            return completed;
        } finally {
            try { NativeSetup.CleanStage(path); }
            catch(Exception) {
                if(completed==null)throw;
                completed.CleanupPending=true;
            }
        }
    }
#endif

#if !NATIVE_ISO
    void IsoInstall() {
        if (busy || transfer!=null || (info!=null && info.Example)) return;
        Heading("Install from a Linux ISO","Use the distribution’s own wizard in a temporary virtualized environment. This preview only saves the installation.");
        back.Visible=true;
        string path=null;
        var label=TextAt(page,"Choose a trusted x86-64 UEFI ISO on C:.",205,122,580,44);
        var choose=ActionAt(page,"Select ISO...",28,123,165,delegate {
            using (var dialog=new OpenFileDialog {Filter="Linux installation media (*.iso)|*.iso"}) {
                if (dialog.ShowDialog(this)==DialogResult.OK) {
                    path=dialog.FileName;
                    label.Text=Path.GetFileName(path);
                }
            }
        });
        TextAt(page,"Publisher's SHA-256",28,175,360,32,10,true);
        var sum=new TextBox {Font=Face(10,false)};
        sum.SetBounds(28,210,760,32); page.Controls.Add(sum);
        TextAt(page,"New virtual disk (GiB)",28,252,235,32,10,true);
        var size=new NumericUpDown {Minimum=16,Maximum=128,Value=32,Font=Face(11,false)};
        size.SetBounds(261,253,110,30); page.Controls.Add(size);
        var grant=new CheckBox { Text="Use WSL setpriv for temporary KVM access for this installation only", Font=Face(10,false) };
        grant.SetBounds(28,293,760,30); page.Controls.Add(grant);
        var progress=TextAt(page,"Requires Ubuntu WSL 2, KVM, offline installer packages and WSLg. The disk stays in Ubuntu. No native boot. If selected above, WSL root runs setpriv to start as your user with KVM access.",28,328,760,96,10,false,Muted);
        var run=ActionAt(page,"Start installer",28,435,246,null,true);
        var cancel=ActionAt(page,"Back",286,435,142,delegate { Home(); });
        run.Click+=async delegate {
            if(busy)return;
            if(path==null) { progress.Text="Select a Linux ISO to install.";return; }
            var expected=sum.Text.Trim().ToLowerInvariant();
            var gib=(int)size.Value;
            bool temporaryKvm=grant.Checked;
            busy=true;
            run.Enabled=grant.Enabled=back.Enabled=choose.Enabled=sum.Enabled=size.Enabled=cancel.Enabled=false;
            progress.Text="Checking the ISO and opening the installer window. Only the new virtual disk is attached. Shut down Linux after installing.";
            try {
                string folder=await Task.Run(()=>StartIso(path,expected,gib,temporaryKvm));
                progress.Text="Saved in Ubuntu at ~/Unsplit/"+folder+"/system.raw. The PC boot menu is unchanged.";
            } catch(Exception ex) {progress.Text=ex.Message;}
            finally {
                busy=false;
                run.Enabled=grant.Enabled=back.Enabled=choose.Enabled=sum.Enabled=size.Enabled=cancel.Enabled=true;
            }
        };
    }
#endif
}
