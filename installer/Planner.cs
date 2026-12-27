using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

sealed partial class Planner : Form
{
    static readonly Color Ink = Color.FromArgb(18, 35, 55), Teal = Color.FromArgb(87, 226, 194),
        Muted = Color.FromArgb(68, 88, 108), Green = Color.FromArgb(0, 99, 87), Paper = Color.FromArgb(243, 247, 249);
    readonly Panel page = new Panel();
    readonly Panel banner = new Panel();
    readonly Label mode;
    readonly Button back;
    readonly List<Font> fonts = new List<Font>();
    Inventory info;
    CancellationTokenSource transfer;
    bool busy;
    string report;
    Button example;

    Font Face(float size, bool bold) {
        var f = fonts.FirstOrDefault(v => v.Size == size && v.Bold == bold);
        if (f == null) { f = new Font("Segoe UI", size, bold ? FontStyle.Bold : FontStyle.Regular); fonts.Add(f); }
        return f;
    }
    Label TextAt(Control parent, string s, int x, int y, int w, int h, float size=10,
                 bool bold=false, Color? color=null) {
        var v = new Label { Text = s, Font = Face(size, bold), ForeColor = color ?? Ink,
            BackColor = Color.Transparent, TextAlign = ContentAlignment.MiddleLeft, UseMnemonic = false };
        v.SetBounds(x, y, w, h);
        parent.Controls.Add(v);
        return v;
    }
    Button ActionAt(Control parent, string s, int x, int y, int w, EventHandler click, bool main=false) {
        var b = new Button { Text=s, FlatStyle=FlatStyle.Flat, BackColor=main ? Teal : Color.White,
            ForeColor = Ink, Font=Face(10,true), Cursor=Cursors.Hand };
        b.FlatAppearance.BorderSize = 1;
        b.FlatAppearance.BorderColor = main ? Teal : Color.FromArgb(204,216,225);
        b.SetBounds(x,y,w,42);
        b.Click += click;
        parent.Controls.Add(b);
        return b;
    }
    Planner() {
        Text = "Unsplit  /  Windows preview";
        AutoScaleMode = AutoScaleMode.None;
        ClientSize = new Size(824, 602);
        AutoScroll = true;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Paper;
        Font = Face(10, false);
        MinimumSize = new Size(620, 490);
        banner.SetBounds(0,0,824,68);
        banner.BackColor = Ink;
        Controls.Add(banner);
        TextAt(banner,"Unsplit",28,0,210,68,20,true,Teal);
        mode = TextAt(banner,"WINDOWS PREVIEW",242,0,384,68,10,true,Color.White);
        mode.TextAlign = ContentAlignment.MiddleRight;
        back = ActionAt(banner,"Start over",650,13,146,delegate { Home(); });
        page.SetBounds(0,68,824,534);
        Controls.Add(page);
        FormClosing += delegate(object s, FormClosingEventArgs e) {
            if (busy) e.Cancel=true;
            if (transfer != null) { transfer.Cancel(); e.Cancel = true; }
        };
        Home();
    }

    protected override void Dispose(bool disposing) {
        base.Dispose(disposing);
        if (disposing) { foreach (var font in fonts) font.Dispose(); fonts.Clear(); }
    }
    void Heading(string title, string intro) {
        page.SuspendLayout();
        while (page.Controls.Count > 0) page.Controls[0].Dispose();
        report = "";
        back.Visible = info != null;
        mode.Text = info == null ? "WINDOWS PREVIEW" : info.Example ? "EXAMPLE     /     SIMULATED PC" :
            "THIS PC     /     " + info.Volume + "     /     " + Inventory.Space(info.Free) + " FREE";
        TextAt(page,title,28,17,767,43,18,true);
        TextAt(page,intro,30,60,761,52,10,false,Muted);
        TextAt(page,MigrationKit.Available ? "Private migration build   /   Keep this installer on the paired PC" :
               "Preview   /   No physical partition or boot changes",29,492,750,30,9,false,Muted);
        page.ResumeLayout();
    }
    void Tile(int x, string heading, string value) {
        var box = new Panel { BackColor=Ink };
        box.SetBounds(x,120,246,84);
        page.Controls.Add(box);
        TextAt(box,heading,16,7,220,29,9,true,Color.White);
        TextAt(box,value,15,33,222,39,15,true,Teal);
    }
    TextBox Details(string text, int y, int height) {
        var details = new TextBox { ReadOnly=true, Multiline=true, Text=text, ScrollBars=ScrollBars.Vertical,
            BackColor=Color.White, ForeColor=Ink, Font=Face(10,false), BorderStyle=BorderStyle.FixedSingle };
        details.SetBounds(28,y,768,height);
        page.Controls.Add(details);
        return details;
    }

    void Home() {
        if (busy) return;
        info = null;
        Heading("Make room for Linux", "Check the Windows system disk, prepare a Linux Mint download or inspect an existing Unsplit image. Everything stays on this PC.");
        string[] names = { "New installation", "Plan migration", "Existing images" };
        if (MigrationKit.Available) names[1]="Migrate Mint";
        string[] helps = { "Plan storage and verify Linux Mint 22.3 Cinnamon installation media.",
                           "Estimate space for a copy while keeping the original Linux partition.",
                           "Check stored Mint images and look for an unfinished session." };
        if (MigrationKit.Available) helps[1]="Copy a Linux partition to Windows storage or review a migration.";
        if (MigrationKit.Available) { names[2]="Manage Mint"; helps[2]="Inspect or export images, reattach Mint or manage the bootloader."; }
        var note = TextAt(page,"Choose a task to scan the Windows disk. Run as administrator for read-only ext4 measurements. The example uses synthetic data.",30,350,762,75,10,false,Muted);
        for (int i=0; i<3; i++) {
            int choice = i;
            var box = new Button { BackColor=Color.White, FlatStyle=FlatStyle.Flat, Cursor=Cursors.Hand,
                Tag=note, AccessibleName=names[i] };
            box.FlatAppearance.BorderSize=0;
            box.FlatAppearance.MouseOverBackColor=Color.FromArgb(222,247,243);
            box.Click += delegate {
                Scan(box,choice);
            };
            box.SetBounds(28,121+75*i,768,65);
            page.Controls.Add(box);
            TextAt(box, (i+1).ToString("00"), 14,0,40,65,11,true,Green);
            TextAt(box, names[i], 54,0,174,65,11,true);
            TextAt(box, helps[i], 236,0,480,65,10,false,Muted);
            TextAt(box, ">", 729,0,35,65,13,true,Green);
            foreach (Control child in box.Controls) child.Click += delegate { box.PerformClick(); };
        }
        var scan = ActionAt(page,"Check this PC",28,435,182,delegate(object sender, EventArgs e) { Scan((Button)sender,-1); },true);
        example = ActionAt(page,"Try an example",222,435,186,delegate { info = Inventory.Sample(); Overview(); });
        ActionAt(page,"Mint ISO tools",420,435,176,delegate { Media(); });
        ActionAt(page,"Install from ISO",608,435,188,delegate { IsoInstall(); });
        scan.Tag = note;
    }
    async void Scan(Button sender, int choice) {
        if (busy) return;
        busy = true;
        var note = (Label)sender.Tag;
        note.Text = "Reading local storage details...";
        page.Enabled = false;
        try {
            var task = Task.Run<Inventory>(Inventory.Scan);
            if (await Task.WhenAny(task, Task.Delay(45000)) != task) throw new TimeoutException();
            info = await task;
            if (IsDisposed) return;
            switch (choice) {
                case 0: Media(); break;
                case 1: Migration(); break;
                case 2: Images(); break;
                default: Overview(); break;
            }
        } catch (Exception) {
            if (!IsDisposed) note.Text = "The scan could not finish. Check storage permissions or use the example.";
        } finally { busy = false; if (!IsDisposed) page.Enabled = true; }
    }
    string Status() {
        var checks = info.Checks().ToList();
        return info.Volume + "    " + info.FileSystem + "    /    " + (info.Healthy ? "Healthy, dirty flag clear" : "Health unconfirmed") +
            "\r\nBitLocker    " + info.Encryption + "      /      Secure Boot    " + info.SecureBoot +
            "      /      Hibernation off    " + (info.HibernateOff ? "Yes" : "Unconfirmed") +
            "\r\n\r\n" + (checks.Count == 0 ? "No Windows-side blockers detected. Offline checks are still required."
                                            : String.Join("\r\n", checks));
    }
    void Overview() {
        Heading("Your Windows disk", "Select a task below. Space estimates are preliminary. Keep your original Linux installation and all recovery partitions.");
        Tile(28,"WINDOWS FREE",Inventory.Space(info.Free));
        Tile(289,"LINUX PARTITIONS",info.Parts.Count(p => p.Type == Inventory.Linux).ToString());
        Tile(550,"EFI FREE",info.EfiFree < 0 ? "Unknown" : (info.EfiFree >> 20) + " MiB");
        report = Status();
        Details(report,220,192);
        ActionAt(page,"New installation",28,435,182,delegate { Media(); },true);
        ActionAt(page,MigrationKit.Available && !info.Example ? "Migrate Mint" : "Plan migration",222,435,172,delegate { Migration(); });
        ActionAt(page,MigrationKit.Available && !info.Example ? "Manage Mint" : "Existing images",406,435,180,delegate { Images(); });
        SaveButton();
    }
    void SaveButton() {
        if (!info.Example) ActionAt(page,"Save summary",598,435,198,delegate {
            using (var dlg = new SaveFileDialog { FileName="unsplit-summary.txt",Filter="Text|*.txt",OverwritePrompt=false }) {
                if (dlg.ShowDialog(this) != DialogResult.OK) return;
                try { Write(dlg.FileName, "Unsplit Windows preview\r\nEstimate only. No changes authorized.\r\n\r\n"+report); }
                catch (Exception) { MessageBox.Show(this,"Choose a new filename in a writable folder.","Unsplit"); }
            }
        });
    }
    static void Write(string path, string text) {
        using (var f = new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
            byte[] bytes = Encoding.UTF8.GetBytes(text);
            f.Write(bytes,0,bytes.Length); f.Flush(true);
        }
    }
    void Images() {
        Heading("Existing images","Shared storage keeps 42 GiB for Windows. Mint adjusts at startup. Fixed images keep their original limit until upgraded. Estimates reflect the last shutdown.");
        string state = info.Images.Count == 0 ? "No matching Mint trial images found." : String.Join("\r\n",info.Images);
        report = state + "\r\n\r\nA header check cannot prove an image is safe to boot. For an unfinished session, keep the image offline and inspect it from a recovery environment.\r\n\r\nRemoving the Windows app leaves all Linux images and boot entries intact.";
        Details(report,122,197);
        if (info.Exportable.Count > 0 && !info.Example) {
            var imageList = new ComboBox { DropDownStyle=ComboBoxStyle.DropDownList };
            imageList.SetBounds(28,334,390,35);
            for (int i=0; i<info.Exportable.Count; i++)
                imageList.Items.Add("Mint image " + (i+1) + "    /    " + Path.GetFileName(Path.GetDirectoryName(info.Exportable[i])).Substring(8,8));
            imageList.SelectedIndex = 0;
            page.Controls.Add(imageList);
            ActionAt(page,"Export verified copy...",430,327,241,delegate {
                Backup(info.Exportable[imageList.SelectedIndex]);
            },true);
            TextAt(page,"Only idle images with supported ext4 headers can be exported.",28,372,765,44,9,false,Muted);
        }
        ActionAt(page,"Back to overview",28,435,198,delegate { Overview(); });
        if (MigrationKit.Available && !info.Example)
            ActionAt(page,"Manage Mint and bootloader",236,435,350,delegate { OpenMigration(true); },true);
        SaveButton();
    }
    void Backup(string source) {
        Heading("Export Mint image", "This copy includes personal files, credentials and keys. Choose a private, encrypted NTFS backup drive outside any synced folders.");
        TextAt(page, "The copy can occupy the entire logical size, even if the original is sparse. Its SHA-256 is checked after writing. This preserves one image only, without Windows, firmware or boot files.",28,129,766,90);
        var status = TextAt(page,"Your original image stays in place.",28,240,766,64,10,true,Green);
        var bar = new ProgressBar();
        bar.SetBounds(28,318,768,12);
        page.Controls.Add(bar);
        var begin = ActionAt(page,"Choose destination...",28,366,250,null,true);
        var cancel = ActionAt(page,"Cancel",293,366,124,delegate { if (transfer != null) transfer.Cancel(); });
        cancel.Enabled = false;
        var prev = ActionAt(page,"Back to images",28,435,184,delegate { Images(); });
        begin.Click += async delegate {
            string path;
            using (var dlg = new SaveFileDialog { FileName="mint-backup.ext4",Filter="Linux image|*.ext4",OverwritePrompt=false }) {
                if (dlg.ShowDialog(this) != DialogResult.OK) return;
                path = dlg.FileName;
            }
            transfer = new CancellationTokenSource();
            var token = transfer.Token;
            prev.Enabled = back.Enabled = begin.Enabled = false;
            cancel.Enabled = true;
            bool verifying = false;
            var progress = new Progress<int>(p => {
                if (transfer == null || transfer.Token != token) return;
                if (p < 0) { verifying = true; p = 0; }
                bar.Value = p;
                status.Text = (verifying ? "Verifying    " : "Copying    ") + p + "%";
            });
            try {
                await Task.Run(() => MintMedia.Export(source, path, token, progress));
                bar.Value = 100;
                status.Text = "Copy verified. Keep this file private.";
            } catch (Exception ex) {
                bar.Value = 0;
                status.Text = token.IsCancellationRequested ? "Export cancelled." :
                    ex is InvalidDataException ? ex.Message : "Export failed. Check the original image, disk space and destination filename.";
            } finally {
                transfer.Dispose(); transfer = null;
                cancel.Enabled = false;
                prev.Enabled = back.Enabled = begin.Enabled = true;
            }
        };
    }
    async void ReviewReclaim(MigrationKit kit) {
        string plan;
        busy=true; page.Enabled=back.Enabled=false; UseWaitCursor=true;
        try {
            plan=await Task.Run(()=>MigrationRunner.Apply(kit,MigrationAction.CheckRecovery,false));
        } catch (Exception ex) {
            MessageBox.Show(this,"Keep the original Mint partition.\r\n\r\n"+ex.Message,"Recovery check stopped");
            return;
        } finally { busy=false; page.Enabled=back.Enabled=true; UseWaitCursor=false; }
        Heading("Reclaim the original Mint partition","This permanently removes original Mint. Mint grows again on its next boot, leaving 42 GiB for Windows. Test recovery on spare hardware first.");
        Details(plan+"\r\n\r\nWindows will save the recovery files, disable WinRE and delete original Mint. Unsplit will register and check the replacement before deleting old WinRE and growing C:. The two trailing partitions stay in place. Only the image on C: will remain bootable as Mint. Interruptions could require reinstalling Windows.",117,146);
        var reviewed=new CheckBox {Text="Independent WinRE testing passed on this layout. I verified the migrated desktop and my files.",AutoSize=false};
        var recovery=new CheckBox {Text="I approve moving WinRE. I have a tested backup or accept losing this entire test PC.",AutoSize=false};
        reviewed.SetBounds(28,266,768,38); recovery.SetBounds(28,305,768,38);
        page.Controls.Add(reviewed); page.Controls.Add(recovery);
        TextAt(page,"Type ERASE ORIGINAL MINT to unlock the final confirmation.",28,343,768,31,10,true);
        var phrase=new TextBox { Font=Face(11,false) };
        phrase.SetBounds(28,380,450,35); page.Controls.Add(phrase);
        ActionAt(page,"Keep both copies",28,435,220,delegate { OpenMigration(); });
        var erase=ActionAt(page,"Reclaim space...",543,435,253,delegate {});
        erase.Enabled=false;
        EventHandler update=delegate { erase.Enabled=reviewed.Checked && recovery.Checked && phrase.Text=="ERASE ORIGINAL MINT"; };
        reviewed.CheckedChanged+=update; recovery.CheckedChanged+=update; phrase.TextChanged+=update;
        erase.Click+=async delegate {
            if (!erase.Enabled || MessageBox.Show(this,"Permanently delete the original Mint installation, relocate Windows Recovery and grow C: now? There is no undo.",
                "Final confirmation",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return;
            busy=true; page.Enabled=back.Enabled=false; UseWaitCursor=true;
            try {
                await Task.Run(()=>MigrationRunner.Apply(kit,MigrationAction.Reclaim,false));
                MessageBox.Show(this,"Windows reports the new recovery registration and a larger C:. Start Mint to grow its image. Verify WinRE, Windows and Mint independently before relying on this installation.");
            } catch (Exception ex) {
                MessageBox.Show(this,"Stop here. Do not retry or reboot until the partition layout and Windows recovery have been checked.\r\n\r\n"+ex.Message,"Inspection required");
            } finally {
                busy=false; page.Enabled=back.Enabled=true; UseWaitCursor=false;
                Home();
            }
        };
    }
    async void OpenMigration(bool manage=false) {
        if (info.Example || !MigrationKit.Available) return;
        if (!info.Admin) {
            try {
                System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(Application.ExecutablePath) {
                    Arguments=manage ? "--manage-mint" : "--migration-review", UseShellExecute=true, Verb="runas", WorkingDirectory=Environment.SystemDirectory
                });
                Close();
            } catch (Exception) { MessageBox.Show(this,"Administrator access was cancelled or unavailable."); }
            return;
        }
        Heading("Move Mint to Windows storage","Private pilot for the paired PC. Keep the original Mint installation available until you have tested the copy and returned to Windows.");
        ActionAt(page,"Back",28,435,114,delegate { Overview(); });
        try {
            var kit=MigrationKit.Load();
            if (MigrationRunner.LegacyInstalled(kit,true)) { CapacityReview(kit,true); return; }
            if (MigrationRunner.LegacyInstalled(kit)) { CapacityReview(kit); return; }
            int slot=MigrationRunner.Slot(kit);
            string progress=MigrationRunner.Progress(kit);
            if (progress!="") {
                if (progress=="Completed") { ShowManagement(kit,MigrationRunner.Management(kit)); return; }
                Details(
                    "Reclamation stopped during this step.\r\n\r\n"+progress+"\r\n\r\nDo not retry automatically. Inspect recovery registration and the partition layout before rebooting.",121,270);
                return;
            }
            if (slot>=0 && MigrationRunner.Accepted(kit)) {
                var managed=MigrationRunner.Management(kit);
                if (manage || !managed.Normal) { ShowManagement(kit,managed); return; }
            }
            if (slot>=0)
                ActionAt(page,"Roll back",154,435,141,delegate { ConfirmMigration(kit,MigrationAction.Rollback); });
            kit.Check(info,false);
            var state=kit.Inspect(kit.Folder);
            string status;
            if (state==CopyState.Unclosed)
                status="An unclosed Mint session was detected. Keep the marker and the original Mint partition. Inspect the image offline before trying another boot.";
            else if (state==CopyState.Partial)
                status="Incomplete copy. Set it aside to keep its files and allow another attempt. This does not free any space.";
            else if (state==CopyState.Returned)
                status=MigrationRunner.Accepted(kit) ?
                    "Boot menu accepted. Both installations are still available. Reclamation is optional and permanently removes original Mint. Keep both copies until independent recovery tests pass." :
                    "Copy and checked shutdown found. Confirm that you reached the desktop and verified your files. You can test again or make Unsplit the first boot menu.";
            else if (state==CopyState.Verified)
                status="Copy verified offline. A clean shutdown has not yet been recorded. Queue a trial and shut down from Mint before returning here.";
            else
                status=(slot<0 ? "Ready for review." : "Staging started. You can renew the one-day approval or undo staging.")+
                    " Windows needs 170 GiB available after turning off hibernation. "+Inventory.Fit(info.Free,170*LinuxUsage.GiB);
            string recovery="";
            bool supported=false;
            if (state==CopyState.Absent || state==CopyState.Returned) {
                busy=true; page.Enabled=back.Enabled=false; UseWaitCursor=true;
                var checking=TextAt(page,"Checking recovery registration, files and space...",28,125,768,50);
                try {
                    recovery="Optional reclamation after testing    /    "+await Task.Run(()=>MigrationRunner.PreviewRecovery(kit));
                    supported=true;
                } catch (Exception ex) {
                    recovery="Keep both installations. Reclamation is unavailable. "+ex.Message;
                } finally {
                    checking.Dispose();
                    busy=false; page.Enabled=back.Enabled=true; UseWaitCursor=false;
                }
            }
            report=status+"\r\n\r\n"+(recovery=="" ? "" : recovery+"\r\n\r\n")+
                "Original Mint    "+Inventory.Space(info.Parts[4].Usage.Used)+" used on partition 5\r\n"+
                "Mint grows on boot    /    42 GiB kept for Windows    /    "+Inventory.Space(info.Free)+" free on C:\r\n\r\n"+
                (state==CopyState.Absent ?
                    "1    On restart, review the copy screen. Copying begins in 15 seconds. Select Restart to skip it.\r\n" :
                    "1    To test again, queue a boot and choose Linux Mint 22.3 Zena (Unsplit).\r\n")+
                "2    Keep power connected. The offline loader checks, copies and verifies Mint, then starts the copy. Changes there persist independently.\r\n"+
                "3    Check your files. Shut down normally and boot Windows. Reopen this page to keep the menu or roll back.\r\n\r\n"+
                "Original Mint, Windows Recovery and OEM partitions stay in place. Reclaiming space requires a separate operation.";
            Details(report,117,300);
            if (state==CopyState.Unclosed) return;
            if (state==CopyState.Partial) {
                if (slot>=0) ActionAt(page,"Set aside incomplete copy",467,435,329,delegate { ConfirmMigration(kit,MigrationAction.Quarantine); });
                return;
            }
            if (slot>=0 && state==CopyState.Returned) {
                if (MigrationRunner.Accepted(kit)) {
                    if (supported) ActionAt(page,"Review reclaim",305,435,218,delegate { ReviewReclaim(kit); });
                }
                else ActionAt(page,"Keep boot menu",305,435,218,delegate { ConfirmMigration(kit,MigrationAction.Accept); });
            }
            ActionAt(page,state==CopyState.Absent ? "Prepare migration" : "Queue one boot",536,435,260,
                delegate { ConfirmMigration(kit,slot<0 ? MigrationAction.Stage : MigrationAction.Retry); },true);
        } catch (Exception ex) {
            Details("Review stopped.\r\n\r\n"+ex.Message+"\r\n\r\n"+Status(),122,285);
        }
    }

    async void ConfirmMigration(MigrationKit kit,MigrationAction action) {
        bool staging=action==MigrationAction.Stage || action==MigrationAction.Retry;
        bool power=staging && !info.HibernateOff;
        bool copy=false;
        if (staging) {
            try { copy=kit.Inspect(kit.Folder)==CopyState.Absent; }
            catch (Exception ex) { MessageBox.Show(this,ex.Message); return; }
        }
        string prompt=staging ? "Install the paired Unsplit files on the EFI partition and queue a one-time boot? "+
            (copy ? "On the next restart, copying begins automatically after a 15-second preview. Use the arrow keys to stop the countdown. Restart skips copying. The verified copy will start with persistent writes." :
                "Select Mint (Unsplit) to run the existing copy with persistent writes.")+
            " No partitions will be deleted."+
            (power ? "\r\n\r\nThis will turn off Windows hibernation and Fast Startup. Keep them off while using the copy." : "")+
            "\r\n\r\nKeep AC connected. Back up important files first. This boot path can cause data loss." :
            action==MigrationAction.Accept ? "Have you verified the migrated desktop and your files? Make Unsplit the first firmware boot entry and keep the original boot options?" :
            action==MigrationAction.Quarantine ? "Rename the incomplete folder on C: to end in .incomplete? It will still consume space." :
            "Remove the paired boot entry, its pending approval and unchanged Unsplit EFI files? The Mint image and original operating systems will remain.";
        if (MessageBox.Show(this,prompt,"Review changes",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,
                            MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return;
        if (action==MigrationAction.Rollback)
            power=MessageBox.Show(this,"Re-enable Windows hibernation if it was on before staging? Keep it off if you use other Linux systems that write to C:.",
                "Windows power settings",MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)==DialogResult.Yes;
        busy=true; page.Enabled=back.Enabled=false; UseWaitCursor=true;
        bool success=false;
        try {
            await Task.Run(()=>MigrationRunner.Apply(kit,action,power));
            success=true;
        } catch (Exception ex) {
            MessageBox.Show(this,"The operation stopped. "+ex.Message+
                "\r\n\r\nStaged files or power changes may remain. Review the current state before restarting. Roll back to withdraw a queued boot.",
                "Review required",MessageBoxButtons.OK,MessageBoxIcon.Warning);
        } finally {
            try { info=await Task.Run<Inventory>(Inventory.Scan); }
            catch (Exception) { info=null; }
            busy=false; page.Enabled=back.Enabled=true; UseWaitCursor=false;
            if (info!=null && info.Admin) OpenMigration(); else Home();
        }
        if (!success) return;
        if (!staging) {
            MessageBox.Show(this,action==MigrationAction.Accept ? "Unsplit is first in the boot order. Original boot entries remain." :
                action==MigrationAction.Rollback ? "Boot changes withdrawn. The Mint image was retained." :
                "The unfinished copy was set aside. Review free space before retrying.");
            return;
        }
        if (MessageBox.Show(this,"One boot queued. Save your work. Restart now or restart manually within 24 hours.\r\n\r\n"+
            (copy ? "Copying starts after 15 seconds. Select Restart to skip the copy." : "Choose Linux Mint 22.3 Zena (Unsplit).")+
            " After checking the copy, shut down normally and return here in Windows.",
            "Restart now?",MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)==DialogResult.Yes) {
            try { MigrationRunner.Restart(); }
            catch (Exception ex) { MessageBox.Show(this,ex.Message+" Restart manually."); }
        }
    }
    void Migration() {
        bool paired=MigrationKit.Available && !info.Example;
        if (paired && info.Admin && !info.Parts.Any(p=>p.Type==Inventory.Linux)) { OpenMigration(); return; }
        Heading(paired ? "Migrate Linux Mint" : "Plan a Linux migration",paired ?
            "Select the original Mint partition. The paired loader verifies Linux offline. Review the changes before approving a one-time boot." :
            "Select a Linux partition to estimate ext4 usage. Copying requires a private installer paired to the disk.");
        var options = new ComboBox { DropDownStyle=ComboBoxStyle.DropDownList,Font=Face(11,false) };
        options.SetBounds(28,121,768,34);
        foreach (var p in info.Parts.Where(p => p.Type == Inventory.Linux)) options.Items.Add(p);
        page.Controls.Add(options);
        var details = Details("",166,247);
        options.SelectedIndexChanged += delegate {
            var selected = (Inventory.Part)options.SelectedItem;
            if (selected == null) return;
            var u = selected.Usage;
            report = selected + "\r\n" + (u == null ? selected.Issue : "Linux in use    " + Inventory.Space(u.Used) +
                "      /      Estimated copy    " + Inventory.Space(u.Estimate) +
                "      /      Windows free    " + Inventory.Space(info.Free) +
                "\r\n" + Inventory.Fit(info.Free,u.Estimate)) +
                "\r\n\r\n" + info.Layout(selected) + "\r\n\r\n" + Status() +
                "\r\n\r\nKernel size, Linux version, other mounts and final EFI space still need verification.";
            details.Text = report;
        };
        if (options.Items.Count > 0) options.SelectedIndex = 0;
        else {
            options.Enabled = false;
            details.Text = report = (info.Problem.Length == 0 ? "No Linux data partition was found on this Windows disk."
                : "The partition map is unavailable. An administrator scan may provide additional details.") + "\r\n\r\n" + Status();
        }
        ActionAt(page,"Back to overview",28,435,198,delegate { Overview(); });
        if (paired) {
            var review=ActionAt(page,info.Admin ? "Review migration" : "Review as administrator",243,435,321,delegate { OpenMigration(); },true);
            Action update=()=>review.Enabled=!info.Admin || options.Items.Count==0 ||
                (info.Parts.Count==7 && options.SelectedItem==info.Parts[4]);
            options.SelectedIndexChanged+=delegate { update(); };
            update();
        }
        SaveButton();
    }

    void Media() {
        Heading("Linux Mint 22.3 Cinnamon", "Prepare the 64-bit ISO from the kernel.org mirror or verify an existing download. A matching SHA-256 is required. This step does not run the ISO.");
        back.Visible = true;
        var prompt = TextAt(page,"Proposed Linux budget (GiB)",28,122,259,34,10,true);
        var size = new NumericUpDown { Minimum=1,Maximum=65536,Value=40,Font=Face(11,false) };
        size.SetBounds(300,124,105,32);
        page.Controls.Add(size);
        var result = TextAt(page,"",28,163,768,71);
        EventHandler calculate = delegate {
            long target = (long)size.Value * LinuxUsage.GiB + MintMedia.Bytes;
            result.Text = "Budget plus ISO    " + Inventory.Space(target) + "     /     " +
                (info == null ? "Check this PC to compare Windows space." : Inventory.Fit(info.Free,target)) +
                "\nPlanning only. This assumes both files are on Windows and excludes installation overhead.";
        };
        size.ValueChanged += calculate;
        calculate(prompt,EventArgs.Empty);
        var status = TextAt(page,info != null && info.Example ? "This example uses sample data. Open the Mint tool from the home screen to check a real ISO." :
            "Download size    2.88 GiB     /     Only a verified download gets the selected filename.",28,243,767,79,10,true,Green);
        var bar = new ProgressBar();
        bar.SetBounds(28,330,768,10); page.Controls.Add(bar);
        var download = ActionAt(page,"Download ISO",28,360,178,null,true);
        var verify = ActionAt(page,"Verify ISO...",218,360,164,null);
        var cancel = ActionAt(page,"Cancel",395,360,130,delegate { if (transfer != null) transfer.Cancel(); });
        cancel.Enabled = false;
        var previous = ActionAt(page,info == null ? "Back" : "Back to overview",28,435,198,delegate { if (info == null) Home(); else Overview(); });
        download.Enabled = verify.Enabled = info == null || !info.Example;
        var iso = ActionAt(page,"Install from ISO",548,435,232,delegate { IsoInstall(); });
        iso.Enabled = info==null || !info.Example;
        EventHandler start = async delegate(object sender, EventArgs args) {
            bool fetch = sender == download;
            string path;
            using (FileDialog dialog = fetch ? (FileDialog)new SaveFileDialog { OverwritePrompt=false } : new OpenFileDialog()) {
                dialog.Filter="Mint ISO|*.iso";
                dialog.FileName=MintMedia.Name;
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                path = dialog.FileName;
            }
            transfer = new CancellationTokenSource();
            var stop = transfer.Token;
            iso.Enabled = size.Enabled = download.Enabled = verify.Enabled = back.Enabled = previous.Enabled = false;
            cancel.Enabled = true;
            bool hashing = !fetch;
            bar.Value = 0;
            status.Text = fetch ? "Connecting to the Mint mirror..." : "Verifying ISO...";
            var progress = new Progress<int>(p => {
                if (transfer == null || transfer.Token != stop) return;
                if (p < 0) { hashing = true; p = 0; }
                bar.Value = p;
                status.Text = (hashing ? "Verifying ISO    " : "Downloading    ") + p + "%";
            });
            try {
                if (fetch) await Task.Run(() => MintMedia.Download(path,stop,progress));
                else await Task.Run(() => MintMedia.Check(path,stop,progress));
                bar.Value = 100;
                status.Text = "Verified    /    This file matches the signed Mint 22.3 Cinnamon checksum.";
            } catch (Exception ex) {
                bar.Value = 0;
                status.Text = stop.IsCancellationRequested ? "Cancelled. No new ISO was published." :
                    ex is InvalidDataException ? ex.Message :
                    "Could not complete the check. Check the connection, free space and file permissions. Use a new filename for a download.";
            } finally {
                transfer.Dispose(); transfer = null;
                cancel.Enabled = false;
                iso.Enabled = size.Enabled = download.Enabled = verify.Enabled = back.Enabled = previous.Enabled = true;
            }
        };
        download.Click += start;
        verify.Click += start;
    }

    [STAThread]
    static int Main(string[] args) {
        if (args.Length==1 && (args[0]=="--check-capacity" || args[0]=="--enable-capacity")) {
            if (!MigrationKit.Available) return 5;
            try {
                Console.WriteLine(MigrationRunner.EnableCapacity(MigrationKit.Load(),args[0]=="--enable-capacity"));
                return 0;
            } catch(Exception ex) { Console.Error.WriteLine(ex.Message); return 1; }
        }
        if (args.Length==1 && (args[0]=="--check-menu-update" || args[0]=="--update-menu")) {
            if (!MigrationKit.Available) return 5;
            try {
                Console.WriteLine(MigrationRunner.UpdateMenu(MigrationKit.Load(),args[0]=="--update-menu"));
                return 0;
            } catch (Exception ex) { Console.Error.WriteLine(ex.Message); return 1; }
        }
#if HARDWARE_TRIAL
        // Only compiled for a privately paired test PC. Use the same preview,
        // mutex, live checks, disk adapter and journal as the interactive review.
        if (args.Length==1 && args[0]=="--reclaim-trial") {
            if (!MigrationKit.Available || !Console.IsInputRedirected || !Console.IsOutputRedirected) return 20;
            try {
                if (Console.ReadLine()!="FIRST PHYSICAL TEST - I ACCEPT LOSS OF THIS PC AND OEM RECOVERY" ||
                    Console.ReadLine()!="ERASE ORIGINAL MINT") return 21;
                var kit=MigrationKit.Load();
                string plan=MigrationRunner.Apply(kit,MigrationAction.CheckRecovery,false);
                Console.WriteLine(plan);
                Console.Out.Flush();
                string review=MigrationKit.Hash(Encoding.UTF8.GetBytes(kit.Layout+"\n"+plan));
                if (Console.ReadLine()!="MOVE WINRE AND EXPAND C: "+review || Console.ReadLine()!=null) return 22;
                MigrationRunner.Apply(kit,MigrationAction.Reclaim,false);
                if (MigrationRunner.Progress(kit)!="Completed") return 23;
                Console.WriteLine("Completed. Test Windows, WinRE and Mint before relying on the installation.");
                return 0;
            } catch (Exception ex) {
                Console.Error.WriteLine(ex.Message);
                return 24;
            }
        }
#endif
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        using (var app = new Planner()) {
            if (args.Length==1 && (args[0]=="--migration-review" || args[0]=="--manage-mint") && MigrationKit.Available) {
                app.info=Inventory.Scan();
                if (app.info.Admin) app.Shown+=delegate { app.OpenMigration(args[0]=="--manage-mint"); }; else return 5;
            }
            if (args.Length == 1 && args[0] == "--check-windows") {
                // Return only a status code. A hosted runner may be a server or use MBR.
                var r = Inventory.Scan();
                if (r.Free < 0 || r.FileSystem == "Unknown") return 8;
                if (r.Parts.Count == 0) return 9;
                r.Validate();
                return 0;
            }
            if (args.Length == 1 && args[0] == "--self-test") {
                if (MigrationKit.Available) MigrationKit.Load();
                app.Show();
                app.example.PerformClick();
                Application.DoEvents();
                if (!app.info.Example || app.page.Controls.OfType<Button>().Any(b => b.Text == "Save summary")) return 1;
                app.Migration();
                if (!app.report.Contains("96.0 GiB") || !app.report.Contains("recovery partition")) return 2;
                app.Images();
                if (!app.report.Contains("128.0 GiB")) return 3;
                app.Media();
                if (app.page.Controls.OfType<Button>().Any(b => b.Text == "Download ISO" && b.Enabled)) return 4;
                app.Home();
                if (app.info != null) return 5;
                string temp = Path.GetTempFileName();
                try {
                    try { Write(temp, "test"); return 6; }
                    catch (IOException) { return new FileInfo(temp).Length == 0 ? 0 : 7; }
                } finally { File.Delete(temp); }
            }
            Application.Run(app);
            return 0;
        }
    }
}
