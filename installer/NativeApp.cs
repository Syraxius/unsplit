using System;
using System.Drawing;
using System.Threading;
using System.Windows.Forms;

// Entry point for the public Windows app. The paired planner has a separate build.
sealed partial class Planner : Form
{
    readonly Panel page = new Panel();
    readonly Panel banner = new Panel();
    CancellationTokenSource transfer;
    bool busy;

    Planner() {
        Text="Unsplit";
        AutoScaleMode=AutoScaleMode.None;
        BackColor=Color.FromArgb(243,247,249);
        Font=Brand.Face(14);
        AutoScroll=true;
        int w=Math.Min(1040,Screen.PrimaryScreen.WorkingArea.Width-28);
        int h=Math.Min(660,Screen.PrimaryScreen.WorkingArea.Height-48);
        ClientSize=new Size(w,h);
        MinimumSize=new Size(640,480);
        MaximumSize=SizeFromClientSize(new Size(1040,660));
        MaximizeBox=false;
        StartPosition=FormStartPosition.CenterScreen;
        ConfigureRail();
        page.SetBounds(216,0,824,660);
        Controls.Add(page);
        FormClosing += delegate(object s, FormClosingEventArgs e) {
            if (busy) e.Cancel=true;
            if (transfer != null) { transfer.Cancel(); e.Cancel = true; }
        };
        Home();
    }

    void Home() {
        if (!busy) Welcome();
    }

    [STAThread]
    static int Main(string[] args) {
#if SIGNED_PROFILES
        bool paired=args.Length==2 && args[0]=="--paired-mint" && BootProfile.ValidDigest(args[1]);
        if(paired || (args.Length==1 && (args[0]=="--import-profile" || args[0]=="--boot-profile"))) {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            return ProfilePrompt.Run(args[0]=="--import-profile",paired?args[1]:null);
        }
#endif
        bool resume = args.Length == 2 && args[0] == "--resume-native" && TrialId(args[1]);
        bool action = args.Length > 0 && (args[0] == NativeSetup.StageAction || args[0] == "--native-menu" ||
            args[0] == "--native-os" || args[0] == "--native-activate" ||
            args[0] == "--native-delete" || args[0] == "--native-import" || args[0] == "--native-drop-import");
#if SIGNED_PROFILES
        if(args.Length==5 && args[0]=="--native-sign")action=true;
#endif
        if (args.Length > 0 && !action && !resume) return 87;

        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        if (action) return NativeSetup.MainAction(args);
        using (var app = new Planner()) {
            if (resume) app.Shown += delegate { app.ResumeTrial(args[1]); };
            Application.Run(app);
        }
        return 0;
    }
}
