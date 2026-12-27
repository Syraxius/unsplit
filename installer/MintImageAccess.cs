// A legacy Mint container can inherit ordinary Windows read/append access.
// Only seal the single validated file on the paired PC, on local confirmation.
using Microsoft.Win32.SafeHandles;
using System;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;

static class MintImageAccess {
    internal const long ImageSize=882L*LinuxUsage.GiB;
    [StructLayout(LayoutKind.Sequential)]
    struct Info {
        internal uint Attributes,CreationLow,CreationHigh,AccessLow,AccessHigh,WriteLow,WriteHigh;
        internal uint Serial,SizeHigh,SizeLow,Links,IndexHigh,IndexLow;
    }
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern SafeFileHandle CreateFile(string name,uint access,uint share,IntPtr security,
        uint mode,uint flags,IntPtr template);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle file,out Info info);
    static readonly SecurityIdentifier Admins=new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid,null);
    static readonly SecurityIdentifier SystemSid=new SecurityIdentifier(WellKnownSidType.LocalSystemSid,null);
    static readonly SecurityIdentifier Installer=new SecurityIdentifier(
        "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464");
    static bool Owner(IdentityReference id) {
        return Admins.Equals(id) || SystemSid.Equals(id) || Installer.Equals(id);
    }
    internal static FileSecurity Private() {
        var acl=new FileSecurity();
        acl.SetAccessRuleProtection(true,false);
        foreach(var id in new[]{Admins,SystemSid})
            acl.AddAccessRule(new FileSystemAccessRule(id,FileSystemRights.FullControl,AccessControlType.Allow));
        return acl;
    }
    internal static bool Restricted(FileSecurity acl) {
        var rules=acl.GetAccessRules(true,true,typeof(SecurityIdentifier)).Cast<FileSystemAccessRule>().ToArray();
        return acl.AreAccessRulesProtected && rules.Length==2 &&
            new[]{Admins,SystemSid}.All(id=>rules.Any(rule=>rule.IdentityReference.Equals(id) &&
                rule.AccessControlType==AccessControlType.Allow && rule.FileSystemRights==FileSystemRights.FullControl &&
                rule.InheritanceFlags==InheritanceFlags.None && rule.PropagationFlags==PropagationFlags.None));
    }
    static void Parent(string dir) {
        MintSlot.Require(MigrationKit.Exists(dir),"Missing Mint directory.");
        var acl=Directory.GetAccessControl(dir);
        var unsafeRights=FileSystemRights.DeleteSubdirectoriesAndFiles|FileSystemRights.Delete|
            FileSystemRights.CreateFiles|FileSystemRights.ChangePermissions|FileSystemRights.TakeOwnership;
        MintSlot.Require(acl.AreAccessRulesProtected && Owner(acl.GetOwner(typeof(SecurityIdentifier))) &&
            !acl.GetAccessRules(true,true,typeof(SecurityIdentifier)).Cast<FileSystemAccessRule>().Any(
                a=>a.AccessControlType==AccessControlType.Allow && !Owner(a.IdentityReference) &&
                (a.PropagationFlags & PropagationFlags.InheritOnly)==0 && (a.FileSystemRights & unsafeRights)!=0),
            "Check Mint directory ownership and permissions first.");
    }
    internal static bool Restrict(FileStream f,bool seal) {
        var acl=f.GetAccessControl();
        MintSlot.Require(Owner(acl.GetOwner(typeof(SecurityIdentifier))),"Unexpected Mint image owner.");
        if(Restricted(acl))return true;
        if(!seal)return false;
        f.SetAccessControl(Private());
        MintSlot.Require(Restricted(f.GetAccessControl()),"Could not restrict access to the Mint image.");
        return true;
    }
    internal static bool Check(string dir,Guid image,bool seal) {
        Parent(dir);
        // Open the link itself. Reject redirection and aliases before reading
        // the filesystem header or applying a protected DACL on this handle.
        const uint read=0x80000000,writeAcl=0x40000,openExisting=3,noFollow=0x00200000;
        var file=Path.Combine(dir,"mint.ext4");
        using(var handle=CreateFile(file,read|writeAcl,0,IntPtr.Zero,openExisting,noFollow,IntPtr.Zero)) {
            Info info;
            if(handle.IsInvalid || !GetFileInformationByHandle(handle,out info))
                throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
            var bad=FileAttributes.ReparsePoint|FileAttributes.Directory|FileAttributes.Compressed|
                    FileAttributes.Encrypted|FileAttributes.ReadOnly;
            MintSlot.Require(info.Links==1 && ((FileAttributes)info.Attributes & bad)==0 &&
                ((FileAttributes)info.Attributes & FileAttributes.SparseFile)!=0,"Unexpected Mint image type or links.");
            using(var f=new FileStream(handle,FileAccess.Read)) {
                MintSlot.Require(f.Length==ImageSize && LinuxUsage.Image(f).Capacity==f.Length,
                    "Check the Mint image and ext4 size.");
                f.Position=1024+104;
                var id=new byte[16];
                MintSlot.Require(f.Read(id,0,id.Length)==id.Length &&
                    BitConverter.ToString(id).Replace("-","").ToLowerInvariant()==image.ToString("N"),
                    "The Mint image identity changed.");
                return Restrict(f,seal);
            }
        }
    }
}
