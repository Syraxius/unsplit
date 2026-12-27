// In-memory firmware. The optional emit mode is only for disposable OVMF.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

static class OwnerTests {
    sealed class Store : IUefi {
        internal Dictionary<string,byte[]> Data=new Dictionary<string,byte[]>();
        internal string Fail,After;
        internal Action Fault;
        internal Action<string> OnRead;
        public byte[] Read(string name) {
            if(OnRead!=null)OnRead(name);
            return Data.ContainsKey(name)?Data[name]:null;
        }
        public void Write(string name,byte[] value) {
            if(name==Fail) { Fail=null; throw new IOException(); }
            if(value.Length==0)Data.Remove(name); else Data[name]=value;
            if(name==After) {After=null;Fault();throw new IOException();}
        }
    }
    static void Check(bool ok) { if(!ok)throw new Exception("Owner request invariant failed."); }
    static void Refuse(Action f) {
        try { f(); } catch(IOException) { return; }
        throw new Exception("Accepted unexpected request.");
    }
    static void Main(string[] args) {
        var der=File.ReadAllBytes(args[0]);
        string code=OwnerRequest.NewCode();
        Check(code.Length==14 && code.All(char.IsDigit));
        string dir=Directory.CreateDirectory(Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N"))).FullName;
        try {
            var journal=new OwnerJournal(dir,Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),der);
            if(args.Length>1) {
                Check(Console.IsOutputRedirected && args.Length==2 && (args[1]=="enroll" || args[1]=="remove"));
                var vars=new Store();
                new OwnerRequest(der,code,args[1]=="remove").Queue(vars,journal,256,()=>{},id=>{});
                Console.WriteLine(code);
                foreach(var pair in vars.Data)
                    Console.WriteLine(pair.Key+" "+BitConverter.ToString(pair.Value).Replace("-",""));
                return;
            }
            foreach(bool remove in new[]{false,true}) {
                string name=remove?"MokDel":"MokNew",auth=remove?"MokDelAuth":"MokAuth";
                var req=new OwnerRequest(der,code,remove);
                var vars=new Store();
                var firmware=new Store();
                firmware.Data["BootOrder"]=new byte[]{1,0,2,0};
                var boot=new BootEntry(firmware,new byte[]{3});
                Action arm=()=>boot.Queue(256);
                Action queue=()=>req.Queue(vars,journal,256,arm,boot.CancelOwnedNext);
                Action cancel=()=>req.Cancel(vars,journal,boot.CancelOwnedNext);
                string wrong=(code[0]=='1'?"0":"1")+code.Substring(1);
                Action wrongCode=()=>new OwnerRequest(der,wrong,remove).Cancel(vars,journal,boot.CancelOwnedNext);
                foreach(string other in new[]{"MokNew","MokAuth","MokDel","MokDelAuth","MokSB","MokDB",
                                             "MokXNew","MokXAuth","MokXDel","MokXDelAuth","MokPW","MokListTrustedNew"}) {
                    vars.Data[other]=new byte[]{1};
                    Refuse(queue);
                    Check(vars.Data.Count==1 && vars.Read(other)[0]==1 && !journal.Exists);
                    vars.Data.Clear();
                }
                foreach(string fail in new[]{name,auth}) {
                    vars.Fail=fail;
                    Refuse(queue);
                    Check(vars.Data.Count==0 && !journal.Exists);
                    // Simulate power loss immediately after the write. A
                    // separate process sees only the journal and NVRAM.
                    vars.After=fail;
                    vars.Fault=()=>vars.Fail=fail;
                    Refuse(queue);
                    Check(vars.Read(fail)!=null && journal.Exists);
                    Refuse(wrongCode);
                    cancel();
                    Check(vars.Data.Count==0 && !journal.Exists);
                }
                foreach(string fail in new[]{"Boot0100","BootNext"}) {
                    firmware.Data.Remove("Boot0100");
                    firmware.After=fail;
                    firmware.Fault=()=>{};
                    Refuse(queue);
                    Check(!journal.Exists && firmware.Read("BootNext")==null && vars.Data.Count==0);
                }
                queue();
                Check(vars.Data.Count==2 && vars.Read(name).Skip(44).SequenceEqual(der) && vars.Read(auth).Length==32);
                Check(!File.ReadAllText(Path.Combine(dir,"owner.pending")).Contains(code));
                var sameList=vars.Read(name);
                cancel();
                int reads=0;
                vars.OnRead=key=>{
                    if(key==name && ++reads==3)vars.Data[name]=sameList;
                };
                Refuse(queue);
                vars.OnRead=null;
                Check(vars.Read(name)==sameList && !journal.Exists);
                vars.Data.Clear();
                queue();
                Refuse(wrongCode);
                Refuse(()=>new OwnerRequest(der,code,!remove).Cancel(vars,journal,boot.CancelOwnedNext));
                var otherKit=new OwnerJournal(dir,Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),der);
                Refuse(()=>req.Cancel(vars,otherKit,boot.CancelOwnedNext));
                Check(firmware.Read("BootNext")!=null && vars.Data.Count==2);
                vars.Fail=auth;
                Refuse(cancel);
                Check(vars.Data.Count==2 && journal.Exists);
                vars.Fail=name;
                Refuse(cancel);
                Check(vars.Read(name)!=null && vars.Read(auth)==null);
                Refuse(wrongCode);
                cancel();
                Check(!journal.Exists && vars.Data.Count==0 && firmware.Read("BootNext")==null);
                queue();
                vars.Data.Remove(name); // MokManager consumed the list, then lost power.
                Refuse(wrongCode);
                Check(vars.Read(auth)!=null);
                vars.Data["MokDB"]=new byte[]{7};
                firmware.Data["BootNext"]=new byte[]{2,0};
                cancel();
                Check(vars.Data.Count==1 && vars.Read("MokDB")[0]==7 &&
                    firmware.Read("BootNext")[0]==2 && !journal.Exists);
                vars.Data.Clear();
                firmware.Data.Remove("BootNext");
                Refuse(()=>req.Queue(vars,journal,256,()=>{
                    firmware.Data["BootNext"]=new byte[]{1,0};arm();
                },boot.CancelOwnedNext));
                Check(vars.Data.Count==0 && !journal.Exists && firmware.Read("BootNext")[0]==1);
                firmware.Data.Remove("BootNext");
                queue();
                vars.Data.Clear();
                Refuse(()=>journal.Reconcile(vars,firmware));
                firmware.Data.Remove("BootNext");
                Check(journal.Reconcile(vars,firmware) && !journal.Exists);
                queue();
                firmware.Fail="BootNext";
                Refuse(cancel);
                Check(journal.Exists && vars.Data.Count==0);
                Refuse(wrongCode);
                cancel();
                Check(!journal.Exists && firmware.Read("BootNext")==null);
                queue();
                byte[] ours=vars.Read(auth);
                vars.Data[auth]=new byte[]{1};
                Refuse(cancel);
                Check(vars.Read(auth).Length==1 && vars.Read(name)!=null && journal.Exists);
                vars.Data[auth]=ours;
                cancel();
                Check(firmware.Read("BootOrder").SequenceEqual(new byte[]{1,0,2,0}));
            }
        } finally {File.Delete(Path.Combine(dir,"owner.pending"));Directory.Delete(dir);}
        Console.WriteLine("PASS owner enrollment, withdrawal, interruption, collisions and rollback");
    }
}
