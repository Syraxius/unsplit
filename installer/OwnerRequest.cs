// Shim's pending requests are separate from both
// the firmware trust databases and the boot-services-only owner key list.
using System;
using System.ComponentModel;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Windows.Forms;
#if SIGNED_PROFILES
using Console=ProfilePrompt;
#endif

sealed partial class WindowsUefi {
    internal sealed class ShimRequests : IUefi {
        static readonly string Vendor=OwnerRequest.Vendor.ToString("B");
        public ShimRequests(WindowsUefi privileged) {
            if(privileged==null)throw new ArgumentNullException("privileged");
        }
        public byte[] Read(string name) {
            if(!OwnerRequest.Pending(name))throw new InvalidDataException("Unexpected request name.");
            return ReadVariable(name,Vendor);
        }
        public void Write(string name,byte[] data) {
            if(name!="MokNew" && name!="MokAuth" && name!="MokDel" && name!="MokDelAuth")
                throw new InvalidDataException("Unexpected request name.");
            if(!SetFirmwareEnvironmentVariableEx(name,Vendor,data,(uint)data.Length,7))
                throw new Win32Exception();
        }
    }
}

// The staged installation's administrator-only directory holds exactly one
// journal. The digest binds the action, boot slot, kit and shim authorization.
// Neither the code nor shim's raw authorization is a field in this record.
sealed class OwnerJournal {
    readonly string path,context;
    internal OwnerJournal(string folder,Guid host,Guid esp,Guid image,byte[] cert) {
        path=Path.Combine(folder,"owner.pending");
        context="Owner-1 "+host.ToString("N")+" "+esp.ToString("N")+" "+image.ToString("N")+" "+
            MigrationKit.Hash(cert)+" ";
    }
    internal bool Exists { get {return MigrationKit.Exists(path);} }
    internal string Record(string action,ushort slot,byte[] proof) {
        if(slot<256 || slot>=512)throw new IOException("Invalid approval slot.");
        var prefix=context+action+" "+slot.ToString("x4")+" ";
        return prefix+MigrationKit.Hash(Encoding.ASCII.GetBytes(prefix).Concat(proof).ToArray())+"\n";
    }
    internal void Start(string data) { RestartRequest.PublishRecord(path,Encoding.ASCII.GetBytes(data)); }
    string Read(out ushort slot) {
        if(!Exists || new FileInfo(path).Length!=context.Length+77)
            throw new IOException("No complete owner request record for this installation.");
        var data=Encoding.ASCII.GetString(File.ReadAllBytes(path));
        if(!data.StartsWith(context,StringComparison.Ordinal) ||
           !System.Text.RegularExpressions.Regex.IsMatch(data.Substring(context.Length),
             @"\AMok(New|Del) 01[0-9a-f]{2} [0-9a-f]{64}\n\z"))
            throw new IOException("Unexpected owner request record.");
        slot=Convert.ToUInt16(data.Substring(context.Length+7,4),16);
        return data;
    }
    internal string Verify(string action,byte[] proof,out ushort slot) {
        var data=Read(out slot);
        var expected=Record(action,slot,proof);
        int difference=0;
        for(int i=0;i<expected.Length;i++)difference|=expected[i]^data[i];
        if(difference!=0)throw new IOException("Cannot verify this approval request.");
        return data;
    }
    internal void Forget(string expected) {
        if(!MigrationKit.Matches(path,expected))throw new IOException("Owner request record changed.");
        File.Delete(path);
    }
    internal bool Reconcile(IUefi vars,IUefi firmware) {
        OwnerRequest.RequireIdle(vars);
        if(!Exists)return false;
        ushort slot;
        var completed=Read(out slot);
        if(firmware.Read("BootNext")!=null)throw new IOException("Review the pending boot before continuing.");
        // No pending request or selection remains. This says nothing about
        // whether the operator approved or declined the certificate.
        OwnerRequest.RequireIdle(vars);
        Forget(completed);
        return true;
    }
}

sealed class OwnerRequest {
    internal static readonly Guid Vendor=new Guid("605dab50-e046-4300-abb6-3dd810dd8b23");
    static readonly Guid X509=new Guid("a5c059a1-94e4-4aa7-87b5-ab155c2bf072");
    static readonly string[] Names={"MokNew","MokAuth","MokDel","MokDelAuth","MokXNew","MokXAuth",
        "MokXDel","MokXDelAuth","MokPW","MokSB","MokDB","MokListTrustedNew"};
    internal static bool Pending(string name) { return Names.Contains(name); }
    readonly string request,auth;
    readonly byte[] list,proof;

    internal static string NewCode() {
        // Numeric input also works on firmware with a US keyboard layout.
        var digits=new StringBuilder();
        using(var rng=RandomNumberGenerator.Create()) {
            var bytes=new byte[32];
            while(digits.Length<14) {
                rng.GetBytes(bytes);
                foreach(byte b in bytes)
                    if(b<250 && digits.Length<14)digits.Append((char)('0'+b%10));
            }
        }
        return digits.ToString();
    }

    internal static void CheckCertificate(byte[] der) {
        if(der.Length<256 || der.Length>3072)
            throw new InvalidDataException("Invalid owner certificate.");
        // Only the public DER certificate embedded by the trusted kit builder.
        using(var cert=new X509Certificate2(der)) {
            if(cert.HasPrivateKey || !der.SequenceEqual(cert.RawData) || cert.Subject!=cert.Issuer ||
                cert.GetKeyAlgorithm()!="1.2.840.113549.1.1.1" || cert.PublicKey.Key.KeySize<3072)
                throw new InvalidDataException("Unexpected owner certificate.");
        }
    }

    internal OwnerRequest(byte[] der,string code,bool remove) {
        if(code.Length!=14 || code.Any(c=>c<'0'||c>'9'))
            throw new InvalidDataException("Invalid approval code.");
        CheckCertificate(der);
        request=remove?"MokDel":"MokNew";
        auth=remove?"MokDelAuth":"MokAuth";
        // EFI_SIGNATURE_LIST with exactly one EFI_CERT_X509_GUID entry.
        using(var stream=new MemoryStream())
        using(var writer=new BinaryWriter(stream)) {
            writer.Write(X509.ToByteArray());
            writer.Write(44+der.Length);
            writer.Write(0);
            writer.Write(16+der.Length);
            writer.Write(Vendor.ToByteArray());
            writer.Write(der);
            list=stream.ToArray();
        }
        using(var sha=SHA256.Create())
            proof=sha.ComputeHash(list.Concat(Encoding.Unicode.GetBytes(code)).ToArray());
    }

    static bool Same(IUefi vars,string name,byte[] bytes) {
        return bytes.SequenceEqual(vars.Read(name)??new byte[0]);
    }
    static void Change(IUefi vars,string name,byte[] before,byte[] after) {
        if(!Same(vars,name,before))throw new IOException("A pending owner request changed.");
        vars.Write(name,after);
        if(!Same(vars,name,after))throw new IOException("Owner request readback failed.");
    }
    internal static void RequireIdle(IUefi vars) {
        if(Names.Any(n=>vars.Read(n)!=null))
            throw new IOException("Finish the pending shim request first.");
    }
    internal void Cancel(IUefi vars,OwnerJournal journal,Action<ushort> cancelBoot) {
        ushort slot;
        var record=journal.Verify(request,proof,out slot);
        var currentList=vars.Read(request);
        var currentAuth=vars.Read(auth);
        if((currentList!=null && !currentList.SequenceEqual(list)) ||
           (currentAuth!=null && !currentAuth.SequenceEqual(proof)))
            throw new IOException("Cannot identify this request. Nothing canceled.");

        // MokManager can consume just the list. An interrupted withdrawal
        // can leave just the list. Authenticate either state from the journal.
        // Always remove authorization first to avoid offering a MOK reset.
        if(currentAuth!=null)Change(vars,auth,proof,new byte[0]);
        if(vars.Read(auth)!=null)throw new IOException("Review the pending shim request.");
        if(currentList!=null)Change(vars,request,list,new byte[0]);
        cancelBoot(slot);
        if(vars.Read(request)!=null || vars.Read(auth)!=null)throw new IOException("Owner request changed.");
        journal.Forget(record);
    }
    internal void Queue(IUefi vars,OwnerJournal journal,ushort slot,Action queueBoot,Action<ushort> cancelBoot) {
        RequireIdle(vars);
        var record=journal.Record(request,slot,proof);
        journal.Start(record);
        bool bootAttempted=false,started=false;
        try {
            RequireIdle(vars);
            if(vars.Read(request)!=null)throw new IOException("Another owner request appeared.");
            started=true;
            vars.Write(request,list);
            if(Names.Any(n=>n!=request && vars.Read(n)!=null) || !Same(vars,request,list))
                throw new IOException("Another shim request appeared.");
            Change(vars,auth,new byte[0],proof);
            if(!Same(vars,request,list) || Names.Any(n=>n!=request && n!=auth && vars.Read(n)!=null))
                throw new IOException("Review the pending shim request.");
            bootAttempted=true;
            queueBoot();
        } catch {
            if(started)Cancel(vars,journal,id=>{if(bootAttempted)cancelBoot(id);});
            else journal.Forget(record);
            throw;
        }
    }
}

// Shared local owner approval. No command line accepts credentials.
static partial class OwnerTrial {
    [DllImport("kernel32.dll")] static extern uint WTSGetActiveConsoleSessionId();
    [DllImport("user32.dll")] static extern bool SetWindowDisplayAffinity(IntPtr window,uint flags);
    // Never print codes or collect them using the shell's line editor.
    // The Windows capture exclusion is best effort. It cannot protect
    // against a camera or a hypervisor recording the guest's framebuffer.
    internal static void RequireConsole() {
#if !SIGNED_PROFILES
        Require(!Console.IsInputRedirected && !Console.IsOutputRedirected && !Console.IsErrorRedirected,
            "Use the local console for owner approval.");
#endif
        Require(!SystemInformation.TerminalServerSession &&
            WTSGetActiveConsoleSessionId()==System.Diagnostics.Process.GetCurrentProcess().SessionId,
            "Use the local desktop for owner approval.");
    }
    static string Approval(bool cancel) {
        RequireConsole();
        using(var window=new Form {Text="Unsplit owner approval",ClientSize=new Size(536,176),
                StartPosition=FormStartPosition.CenterScreen,FormBorderStyle=FormBorderStyle.FixedDialog,
                MinimizeBox=false,MaximizeBox=false,ShowInTaskbar=false})
        using(var timer=new Timer {Interval=250})
        using(var font=new Font(FontFamily.GenericMonospace,18)) {
            var text=new Label {Left=20,Top=16,Width=496,Height=36,Text=cancel ?
                "Enter the pending 14-digit code to withdraw this request." :
                "Save this code privately for MokManager or cancellation. It disappears in 30 seconds."};
            var display=new Label {Left=20,Top=60,Width=496,Height=40,Font=font};
            var input=new TextBox {Left=20,Top=60,Width=496,Font=font,MaxLength=14,
                UseSystemPasswordChar=true,ShortcutsEnabled=false,Visible=cancel};
            var ok=new Button {Left=320,Top=116,Width=196,Height=36,
                Text=cancel?"Withdraw request":"I saved the code",Enabled=false};
            var back=new Button {Left=20,Top=116,Width=120,Height=36,
                Text="Cancel",DialogResult=DialogResult.Cancel};
            window.Controls.AddRange(new Control[]{text,display,input,ok,back});
            display.Visible=!cancel;
            window.CancelButton=back;
            string result=null;
            var lifetime=new System.Diagnostics.Stopwatch();
            window.Shown+=delegate {
                if(!SetWindowDisplayAffinity(window.Handle,0x11)) {window.Close();return;}
                lifetime.Start();
                timer.Start();
                if(cancel)input.Focus();
                else {display.Text=OwnerRequest.NewCode();ok.Enabled=true;}
            };
            input.TextChanged+=delegate {ok.Enabled=input.Text.Length==14 && input.Text.All(c=>c>='0' && c<='9');};
            ok.Click+=delegate {
                if(lifetime.IsRunning && lifetime.Elapsed.TotalSeconds<30)
                    result=cancel?input.Text:display.Text;
                window.Close();
            };
            timer.Tick+=delegate {if(lifetime.Elapsed.TotalSeconds>=30)window.Close();};
            window.Deactivate+=delegate {if(lifetime.IsRunning)window.Close();};
            window.FormClosing+=delegate {timer.Stop();lifetime.Stop();input.Clear();display.Text="";};
            window.ShowDialog();
            Require(result!=null,"Approval canceled, expired or unavailable. No firmware changes.");
            return result;
        }
    }
    static void Require(bool ok,string error) { NativeImage.Check(ok,error); }
    static void Publish(string folder,string name,byte[] bytes) {
        string path=Path.Combine(folder,name);
        if(!MigrationKit.Exists(path))MigrationKit.Create(path,bytes);
        Require(new FileInfo(path).Length==bytes.Length && File.ReadAllBytes(path).SequenceEqual(bytes),
                "Unexpected owner approval file.");
    }
    internal static bool Handles(string action) {
        return new[]{"cancel-enroll","cancel-remove","remove","enroll","queue"}.Contains(action);
    }
    internal static string Folder(byte[] cert) {
        return "Unsplit-Owner-"+MigrationKit.Hash(cert).Substring(0,32);
    }
    internal static BootEntry Entry(IUefi nv,Inventory.Part esp,long sector,byte[] cert) {
        return new BootEntry(nv,BootEntry.EncodePath(esp.Id,esp.Start,esp.Size,"Unsplit owner approval",
            @"\EFI\"+Folder(cert)+@"\shimx64.efi",checked((uint)esp.Number),sector));
    }
    internal static void Stage(string path,long free,byte[] manager,byte[] shim) {
        long missing=manager.LongLength+shim.LongLength;
        if(MigrationKit.Exists(path)) {
            foreach(string f in Directory.GetFileSystemEntries(path)) {
                string name=Path.GetFileName(f);
                byte[] file=name=="shimx64.efi"?shim:name=="mmx64.efi"?manager:null;
                Require(file!=null && MigrationKit.Exists(f) && new FileInfo(f).Length==file.Length &&
                    File.ReadAllBytes(f).SequenceEqual(file),"Unexpected file in the approval folder.");
                missing-=file.LongLength;
            }
        }
        if(missing==0)return;
        Require(free>=(24L<<20)+missing,"Check free space on the EFI partition.");
        Directory.CreateDirectory(path);
        Publish(path,"mmx64.efi",manager);
        Publish(path,"shimx64.efi",shim);
    }
    internal static bool ApprovalOperation(string action,Inventory pc,Inventory.Part esp,string storage,
            Guid imageId,byte[] cert,byte[] manager,byte[] shim) {
        Require(Handles(action),"Unknown owner operation.");
        var nv=new WindowsUefi();
        var requests=new WindowsUefi.ShimRequests(nv);
        bool cancel=action=="cancel-enroll" || action=="cancel-remove";
        bool remove=action=="remove" || action=="cancel-remove";
        var journal=new OwnerJournal(storage,pc.Parts[pc.OS].Id,esp.Id,imageId,cert);
        if(!cancel && journal.Reconcile(requests,nv))
            Console.WriteLine("No approval remains pending. Enrollment status is unknown.");
        if(action=="queue")return false;
        string fingerprint=MigrationKit.Hash(cert);
        string folder=Folder(cert);
        var entry=Entry(nv,esp,pc.Sector,cert);
        var slots=Enumerable.Range(256,256).Select(n=>(ushort)n).Where(entry.Matches).ToArray();
        Require(slots.Length<=1 && (slots.Length==0 || !entry.Registered(slots[0])),
                "Cannot identify a temporary approval entry.");
        Console.WriteLine("Unsplit owner certificate SHA-256  "+fingerprint);
        // Shim 16.1 displays the legacy thumbprint in two rows. Only the
        // SHA-256 fingerprint above is used for builder verification.
        using(var publicCert=new X509Certificate2(cert)) {
            byte[] display=publicCert.GetCertHash();
            Console.WriteLine("MokManager display only (SHA-1)");
            for(int i=0;i<display.Length;i+=10)
                Console.WriteLine(BitConverter.ToString(display,i,10).Replace('-',' '));
        }
        if(cancel) {
            var pending=new OwnerRequest(cert,Approval(true),remove);
            pending.Cancel(requests,journal,entry.CancelOwnedNext);
            Console.WriteLine("No matching approval is pending. Verify the enrolled keys separately.");
            return true;
        }
        OwnerRequest.RequireIdle(requests);
        entry.RequireWindowsDefault(esp,pc.Sector);
        Require(!MigrationKit.Exists(Path.Combine(storage,"restart.req")),
                "Finish the pending Linux switch first.");
        RestartRequest.CheckUpdates();
        ushort id=slots.Length==0?entry.Allocate():slots[0];
        Console.WriteLine(remove ? "Request removal of this certificate from shim." :
            "This certificate will let shim trust code signed by this owner key.");
        Console.WriteLine("Compare the builder fingerprint. Type "+action+" to request local approval.");
        Require(Console.ReadLine()==action,"No request queued.");
        var request=new OwnerRequest(cert,Approval(false),remove);
        MigrationRunner.WithEsp(esp.Id,efi=>{
            string path=efi+folder;
            Stage(path,new DriveInfo(Path.GetPathRoot(efi)).AvailableFreeSpace,manager,shim);
        });
        entry.RequireWindowsDefault(esp,pc.Sector);
        request.Queue(requests,journal,id,()=>entry.QueueFromWindows(id,esp,pc.Sector),entry.CancelOwnedNext);
#if SIGNED_PROFILES
        using(var shown=new X509Certificate2(cert)) {
            byte[] rows=shown.GetCertHash();
            for(int i=0;i<rows.Length;i+=10)
                Console.WriteLine(BitConverter.ToString(rows,i,10).Replace('-',' '));
        }
#endif
        Console.WriteLine("Request queued. Restart and choose "+(remove?"Delete MOK":"Enroll MOK")+
            " in MokManager. Open View key 0 and compare both rows before confirming.");
        return true;
    }
}
