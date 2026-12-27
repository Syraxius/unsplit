using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

// The visible string is not the authorization. Only individual keystrokes
// advance the confirmation. Backspace corrects the last character.
sealed class NameConfirmation : TextBox {
    string typed="";
    public string Typed { get { return typed; } }
    public void ResetName() { typed=""; Text=""; }
    public NameConfirmation() {
        ReadOnly=true; ShortcutsEnabled=false; AllowDrop=false; ImeMode=ImeMode.Disable;
        ContextMenu=new ContextMenu(); BackColor=Color.White;
        AccessibleName="Type the exact name of the Mint installation";
    }
    protected override void OnKeyPress(KeyPressEventArgs e) {
        e.Handled=true;
        if (e.KeyChar=='\b' && typed.Length>0) typed=typed.Substring(0,typed.Length-1);
        else if (!Char.IsControl(e.KeyChar) && typed.Length<64) typed+=e.KeyChar;
        Text=typed; SelectionStart=typed.Length;
    }
}

sealed partial class Planner {
    const string AttachTitle="Reattach existing Unsplit image";
    void CapacityReview(MigrationKit kit,bool shared=false) {
        if (shared) Heading("Update Mint startup","Update the paired boot files for your existing shared image. Your partitions, Mint files and menu preferences stay in place.");
        else Heading("Share Windows space with Mint","Your earlier installation has a fixed 128 GiB image. The next Mint boot can expand it without moving any partitions.");
        long ceiling=MigrationKit.Ceiling(info.Parts[info.OS].Size);
        Tile(28,"IMAGE LIMIT",Inventory.Space(ceiling));
        Tile(289,"WINDOWS FREE",Inventory.Space(info.Free));
        Tile(550,"WINDOWS MARGIN","42 GiB");
        TextAt(page,shared ? "This update improves shutdown checks and boot reports. Setup verifies the existing installation and saves the current boot files before switching the menu." :
            "The image grows once to the new limit. At each boot Mint adjusts its available space to what Windows has left, minus the margin and filesystem overhead.",28,221,755,84);
        TextAt(page,shared ? "Back up your files first and keep the PC plugged in. If the previous session did not close cleanly, check Windows and Mint storage before updating." :
            "Back up your files first and keep the PC plugged in. Setup saves the previous boot files, but those alone cannot undo an expanded filesystem. Do not interrupt the next Mint startup.",28,313,756,98,10,true);
        ActionAt(page,"Back to images",28,435,207,delegate { Images(); });
        ActionAt(page,shared ? "Update Mint startup..." : "Enable shared space...",503,435,293,async delegate {
            if (busy || MessageBox.Show(this,shared ? "Update the paired Mint startup files now? Keep a separate backup." :
                "Update the paired boot files and enable growth on the next Mint boot? Keep a separate backup.",
                shared ? "Update Mint startup" : "Enable shared space",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return;
            busy=true; page.Enabled=back.Enabled=false; UseWaitCursor=true;
            try {
                MessageBox.Show(this,await Task.Run(()=>MigrationRunner.EnableCapacity(kit,true)),"Unsplit"); busy=false;
                Home();
            } catch(Exception ex) { MessageBox.Show(this,ex.Message,"Check boot files before restarting"); }
            finally { busy=false; page.Enabled=back.Enabled=true; UseWaitCursor=false; }
        },true);
    }
    void ShowManagement(MigrationKit kit,ManagedMint state,string message="") {
        Heading("Manage Mint and bootloader",message!="" ? message : state.Pending!="" ?
            "An earlier operation stopped. Review the same action to finish it. Nothing resumes automatically." :
            "Removing the Windows app keeps the image and bootloader. Manage them separately here. No partitions will change.");
        TextAt(page,ManagedMint.Name,28,117,550,38,14,true);
        TextAt(page,state.Image=="Attached" ? (state.Menu ? "Attached to the boot menu" : "Attached, waiting for bootloader restoration") :
            state.Image=="Detached" ? "Detached. Your image is still on C:." : "Deleted. A trusted export is required to restore Mint.",
            28,154,762,38,10,false,Muted);
        if (state.Image!="Deleted") {
            var remove=ActionAt(page,state.Image=="Detached" ? "Delete retained image..." : "Uninstall Mint...",28,201,243,
                delegate { RemoveMint(kit,state); });
            remove.Enabled=state.Allows(ManageAction.Detach) || state.Allows(ManageAction.Delete);
        }
        if (state.Image!="Attached")
            ActionAt(page,AttachTitle,287,201,350,delegate { AttachMint(kit,state); },true).Enabled=state.Allows(ManageAction.Reattach);
        TextAt(page,"Unsplit bootloader",28,265,550,38,14,true);
        TextAt(page,state.Menu ? "Installed. Your preferences stay in place when the menu is updated." :
            "Removed. Windows starts directly. You can restore the menu and saved preferences.",
            28,304,760,36,10,false,Muted);
        var change=state.Menu ? ManageAction.RemoveMenu : ManageAction.RestoreMenu;
        ActionAt(page,state.Menu ? "Remove bootloader..." : "Restore bootloader...",28,351,243,
            delegate { BootReview(kit,state); },!state.Menu).Enabled=state.Allows(change);
        if (state.Normal) ActionAt(page,"Update boot menu",287,351,235,async delegate {
            if (busy || MessageBox.Show(this,"Back up and update the Unsplit menu on the EFI partition now?",
                "Update boot menu",MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return;
            busy=true; page.Enabled=back.Enabled=false; UseWaitCursor=true;
            try { MessageBox.Show(this,await Task.Run(()=>MigrationRunner.UpdateMenu(kit,true)),"Unsplit"); }
            catch(Exception ex) { MessageBox.Show(this,ex.Message,"Check boot menu before restart"); }
            finally { busy=false; page.Enabled=back.Enabled=true; UseWaitCursor=false; }
        });
        ActionAt(page,"Back to images",28,435,200,delegate(object sender,EventArgs e) { ((Button)sender).Tag=TextAt(page,"",252,435,300,38); Scan((Button)sender,2); });
        if (state.Normal && info.Parts.Any(p=>p.Type==Inventory.Linux))
            ActionAt(page,"Review migration",547,435,249,delegate { OpenMigration(); });
    }
    void RemoveMint(MigrationKit kit,ManagedMint state) {
        bool retained=state.Image=="Detached";
        Heading(retained ? "Delete the retained image?" : "Uninstall Linux Mint?",
            "Only the paired Mint image on C: is affected. Windows, recovery partitions and the bootloader stay in place. Export personal files first.");
        var keep=new RadioButton { Text="Keep the image on C: for reattachment",Checked=true,Enabled=state.Allows(ManageAction.Detach) };
        var erase=new RadioButton { Text="Permanently delete the image and all files inside it",Enabled=state.Allows(ManageAction.Delete) };
        keep.SetBounds(28,116,756,36); erase.SetBounds(28,157,756,36);
        page.Controls.Add(keep); page.Controls.Add(erase);
        var effect=TextAt(page,"",28,202,764,58,10,true,Green);
        TextAt(page,"Type the name exactly as shown. Paste is disabled. Use Backspace to correct a typo.",28,267,766,33);
        TextAt(page,ManagedMint.Name,28,303,760,36,13,true);
        var name=new NameConfirmation { Font=Face(12,false) };
        name.SetBounds(28,350,474,40); page.Controls.Add(name);
        var match=TextAt(page,"",518,346,277,40,10,true);
        ActionAt(page,"Cancel",28,435,158,delegate { ShowManagement(kit,state); });
        var next=ActionAt(page,"",533,435,263,delegate {
            var action=erase.Checked ? ManageAction.Delete : ManageAction.Detach;
            if (name.Typed!=ManagedMint.Name || !state.Allows(action)) return;
            string warning=erase.Checked ?
                "Permanently delete Linux Mint 22.3 Zena and all files in its image now? This bypasses the Recycle Bin. There is no undo." :
                "Remove Linux Mint 22.3 Zena from Unsplit and keep its image on C:? It will be unavailable until reattached.";
            if (MessageBox.Show(this,warning,"Confirm Mint removal",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,
                MessageBoxDefaultButton.Button2)==DialogResult.Yes) RunManagement(kit,state,action,name.Typed,null);
        });
        EventHandler update=delegate {
            next.Enabled=name.Typed==ManagedMint.Name && (erase.Checked ? erase.Enabled : keep.Enabled && keep.Checked);
            next.Text=erase.Checked ? "Delete image..." : "Detach and keep...";
            effect.Text=erase.Checked ? "This permanently erases Mint, including your home folder. The Recycle Bin cannot recover it." :
                "Mint will disappear from the menu. Its files will stay on C: and continue to use space.";
            effect.ForeColor=erase.Checked ? Color.Maroon : Green;
            match.Text=next.Enabled ? "Name matches" : name.Typed=="" ? "" :
                ManagedMint.Name.StartsWith(name.Typed,StringComparison.Ordinal) ? "Keep typing" : "Name does not match";
        };
        erase.CheckedChanged+=delegate { name.ResetName(); update(null,EventArgs.Empty); };
        keep.CheckedChanged+=update; name.TextChanged+=update;
        if (!keep.Enabled) erase.Checked=true;
        update(null,EventArgs.Empty);
        name.Focus();
    }
    void BootReview(MigrationKit kit,ManagedMint state) {
        bool remove=state.Menu;
        Heading(remove ? "Remove the Unsplit bootloader?" : "Restore the Unsplit bootloader?",
            remove ? "Windows Boot Manager will start first. This does not delete the Mint image or change partitions." :
            "Unsplit will start first. The installer will verify the paired files and use your saved menu settings.");
        TextAt(page,remove ? "First, test the direct Windows boot" : "What will appear at startup",28,124,763,44,14,true);
        TextAt(page,remove ?
            "Restart and select Windows Boot Manager in the computer's firmware boot menu. Selecting Windows inside Unsplit does not count. Return to this page after the direct boot." :
            state.Image=="Attached" ? "Windows and the paired Mint image will be available. The current Windows boot option stays in the firmware menu." :
            "Windows will be available. Mint stays off the menu until you reattach its image.",28,174,752,85);
        TextAt(page,remove ?
            "The installer checks that boot before removing the Unsplit entry and its EFI programs. It keeps preferences and any saved menu backup. Restore the bootloader to use an attached image again." :
            "Keep this PC plugged in. If the firmware entry is occupied by another loader, restoration stops without replacing it.",28,278,753,97,10,false,Muted);
        ActionAt(page,"Cancel",28,435,158,delegate { ShowManagement(kit,state); });
        ActionAt(page,remove ? "Remove bootloader" : "Restore bootloader",506,435,290,delegate {
            RunManagement(kit,state,remove ? ManageAction.RemoveMenu : ManageAction.RestoreMenu,null,null);
        },!remove);
    }
    void AttachMint(MigrationKit kit,ManagedMint state) {
        bool import=state.Image=="Deleted";
        Heading(AttachTitle,"Only a previously managed image for this paired installation can be attached. Use Migrate Mint for a Linux partition.");
        TextAt(page,ManagedMint.Name,28,129,740,45,14,true);
        TextAt(page,import ?
            "Choose a trusted .ext4 export from this installation. Unsplit checks its identity, copies it to C: and verifies the copy. Allow 170 GiB free. Existing images are never overwritten." :
            "Unsplit checks the retained image on C:, its filesystem identity and the last clean shutdown. No files are copied or moved.",
            28,185,750,95);
        TextAt(page,state.Menu ? "Mint will be added back to the Unsplit menu." :
            "The bootloader is still removed. Restore it separately when you want Mint in the menu.",28,290,756,75,10,true,Green);
        ActionAt(page,"Cancel",28,435,158,delegate { ShowManagement(kit,state); });
        ActionAt(page,import ? "Choose trusted export..." : "Reattach image",506,435,290,delegate {
            string file=null;
            if (import && !File.Exists(Path.Combine(kit.Folder,"mint.ext4"))) {
                using (var dlg=new OpenFileDialog { Filter="Unsplit image|*.ext4" }) {
                    if (dlg.ShowDialog(this)!=DialogResult.OK) return;
                    file=dlg.FileName;
                }
            }
            RunManagement(kit,state,ManageAction.Reattach,null,file);
        },true);
    }
    void LastMint(MigrationKit kit,ManagedMint state) {
        Heading(state.Image=="Deleted" ? "Mint image deleted" : "Mint detached",
            state.Image=="Deleted" ? "The image and its contents were permanently removed." : "Your Mint image is still on C:. You can reattach it later.");
        TextAt(page,"No attached Unsplit images remain",28,132,758,50,15,true);
        TextAt(page,"You can keep the Unsplit menu for later or remove it and start Windows directly. Removing the bootloader is optional and requires a separate review.",28,193,750,96);
        ActionAt(page,"Keep bootloader",28,435,234,delegate { ShowManagement(kit,state); },true);
        ActionAt(page,"Review bootloader removal",463,435,333,delegate { BootReview(kit,state); });
    }
    async void RunManagement(MigrationKit kit,ManagedMint state,ManageAction action,string typed,string file) {
        if (busy) return;
        busy=true; back.Enabled=false;
        Heading("Applying your choice","Keep this PC plugged in. Do not restart while Unsplit checks and updates the paired files.");
        var status=TextAt(page,"Checking installation...",28,147,763,57,12,true,Green);
        var bar=new ProgressBar(); bar.SetBounds(28,222,768,16); page.Controls.Add(bar);
        var progress=new Progress<int>(p=>{
            if (!status.IsDisposed) { status.Text=p<0 ? "Verifying copy..." : "Copying image..."; bar.Value=Math.Max(0,p); }
        });
        var stop=new CancellationTokenSource();
        var cancel=ActionAt(page,"Cancel copy",28,435,180,delegate { stop.Cancel(); });
        cancel.Visible=file!=null;
        ManagedMint result;
        try {
            result=await Task.Run(()=>MigrationRunner.Manage(kit,state,action,typed,file,stop.Token,progress));
        } catch (Exception ex) {
            MessageBox.Show(this,"Check the current installation before restarting. Changes may be incomplete.\r\n\r\n"+
                (stop.IsCancellationRequested ? "Copy cancelled." : ex.Message),"Management stopped",MessageBoxButtons.OK,MessageBoxIcon.Warning);
            Home(); return;
        } finally {
            stop.Dispose(); busy=false; back.Enabled=true;
        }
        if (result.Menu && (action==ManageAction.Detach || action==ManageAction.Delete)) LastMint(kit,result);
        else ShowManagement(kit,result,action==ManageAction.Reattach ? "Mint reattached." :
            action==ManageAction.RemoveMenu ? "Bootloader removed. Windows Boot Manager is first." :
            action==ManageAction.RestoreMenu ? "Bootloader restored. Unsplit is first." :
            action==ManageAction.Detach ? "Mint detached. Image retained." : "Mint image deleted.");
    }
}
