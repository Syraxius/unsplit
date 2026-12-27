// Lab-only binding for the disposable conversion.
using System;
using System.Linq;
using System.Text;

static partial class OwnerTrial {
    internal static bool Operation(string action,Inventory pc,NativeImage image) {
        var esp=pc.Parts.Single(p=>p.Type==Inventory.Esp && p.SystemPartition);
        Require(esp.Id==new Guid(Encoding.ASCII.GetString(ProtectedTrial.Resource("esp"))),
                "The approved boot files belong to another system partition.");
        if(!Handles(action))return false;
        NativeSetup.Owned(image.Folder);
        Require(MigrationKit.Hash(NativeImage.Read(image.Folder).Manifest)==MigrationKit.Hash(image.Manifest),
                "Stage the paired installation before requesting owner approval.");
        return ApprovalOperation(action,pc,esp,image.Folder,new Guid(image.Id),ProtectedTrial.Resource("owner.der"),
            ProtectedTrial.Resource("manager.efi"),ProtectedTrial.Resource("shim.efi"));
    }
}
