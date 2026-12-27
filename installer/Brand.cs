// Shared drawing and confirmation controls for the ISO installer and setup.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Reflection;
using System.Windows.Forms;

static class Brand {
    internal static Color Hex(int rgb) { return Color.FromArgb(255, Color.FromArgb(rgb)); }
    internal static readonly Color Ink=Hex(0x10233a), Dark=Hex(0x0e2035), Muted=Hex(0x506479),
        Page=Hex(0xf5f8fa), Rule=Hex(0xd6e0e8), Teal=Hex(0x006959), Bright=Hex(0x53e6c2),
        Soft=Hex(0xe2f7f1), White=Color.White, Rust=Hex(0x993619), Warn=Hex(0xfff0e3);
    static readonly Dictionary<int,Font> faces=new Dictionary<int,Font>();
    internal static Font Face(int px,bool bold=false) {
        int key=bold?-px:px;
        Font f;
        if(!faces.TryGetValue(key,out f)) {
            f=new Font(Type.GetType("Mono.Runtime")==null?"Segoe UI":"DejaVu Sans",px,
                bold?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Pixel);
            faces.Add(key,f);
        }
        return f;
    }
    internal static string Release {
        get { return "Alpha "+Assembly.GetExecutingAssembly().GetName().Version.Build; }
    }
    // Keep text as a single run. Let the platform shape letter pairs and
    // measure using the same renderer as the final control.
    internal static Font MonoFace {
        get { return monoFace??(monoFace=new Font(Type.GetType("Mono.Runtime")==null?
            "Consolas":"DejaVu Sans Mono",14,FontStyle.Regular,GraphicsUnit.Pixel)); }
    }
    static Font monoFace;
    internal static Label Text(Control parent,string text,int x,int y,int w,int h,int px=14,
                              bool bold=false,Color? color=null) {
        var label=new Label {Text=text,UseMnemonic=false,BackColor=Color.Transparent,Font=Face(px,bold),
            ForeColor=color??Ink,TextAlign=ContentAlignment.MiddleLeft};
        label.SetBounds(x,y,w,h); parent.Controls.Add(label);
        return label;
    }
    internal static Label Paragraph(Control parent,string text,int x,int y,int width,int px=15,Color? color=null) {
        var label=Text(parent,text,x,y,width,1,px,false,color);
        label.TextAlign=ContentAlignment.TopLeft;
        label.Height=label.GetPreferredSize(new Size(width,0)).Height+2;
        return label;
    }
    // A wrapped identifier can acquire a visible hyphen that is not part
    // of the name. Keep even a wide 56-character name on a single line.
    internal static void FitName(Label label) {
        if(label.GetPreferredSize(new Size(label.Width,0)).Height>label.Font.Height+2)
            label.Font=MonoFace;
    }
    // Preserve the native selection, focus and keyboard behavior of a text field.
    internal static TextBox Field(Control parent,int x,int y,int width,string value,string label,bool readOnly) {
        var panel=Block(parent,x,y,width,40,readOnly?Page:White);
        var field=new TextBox {AccessibleName=label,ReadOnly=readOnly,Text=value,BorderStyle=BorderStyle.None,
            BackColor=panel.BackColor,ForeColor=Ink,Font=readOnly?MonoFace:Face(16)};
        panel.Controls.Add(field);
        field.SetBounds(12,(panel.Height-field.PreferredHeight)/2,width-24,field.PreferredHeight);
        panel.Paint+=delegate(object s,PaintEventArgs e) {
            using(var pen=new Pen(field.Focused?Teal:readOnly?Rule:Hex(0x8094a6)))
                e.Graphics.DrawRectangle(pen,0,0,panel.Width-1,panel.Height-1);
        };
        field.GotFocus+=delegate{panel.Invalidate();};
        field.LostFocus+=delegate{panel.Invalidate();};
        panel.Click+=delegate{field.Focus();};
        return field;
    }
    internal static Panel Block(Control parent,int x,int y,int w,int h,Color background,bool border=false) {
        var panel=new Panel {BackColor=background};
        if(border) panel.Paint+=delegate(object s,PaintEventArgs e) {
            using(var pen=new Pen(Rule)) e.Graphics.DrawRectangle(pen,0,0,panel.Width-1,panel.Height-1);
        };
        panel.SetBounds(x,y,w,h); parent.Controls.Add(panel);return panel;
    }
    internal static void Logo(Graphics g, int x,int y,int size) {
        var state=g.Save();
        g.SmoothingMode=SmoothingMode.AntiAlias;
        g.TranslateTransform(x,y);g.ScaleTransform(size/100f,size/100f);
        using(var p=new Pen(Bright,15)) {
            p.StartCap=p.EndCap=LineCap.Round;
            g.DrawLine(p,15,16,15,53);g.DrawArc(p,15,18,70,70,0,180);g.DrawLine(p,85,53,85,16);
            p.Color=White;g.DrawLine(p,50,16,50,52);
        }
        g.Restore(state);
    }
    internal static void Icon(Graphics g,string name,int x,int y,Color color) {
        var state=g.Save();
        g.TranslateTransform(x,y); g.SmoothingMode=SmoothingMode.AntiAlias;
        using(var p=new Pen(color,1.65f)) {
            p.LineJoin=LineJoin.Round; p.StartCap=p.EndCap=LineCap.Round;
            switch(name) {
            case "folder":
                g.DrawPolygon(p,new[]{new Point(1,4),new Point(8,4),new Point(10,6),new Point(19,6),new Point(19,17),new Point(1,17)});
                g.DrawLine(p,1,9,19,9);break;
            case "home":
                g.DrawLines(p,new[]{new Point(1,9),new Point(10,2),new Point(19,9)});
                g.DrawLines(p,new[]{new Point(3,8),new Point(3,18),new Point(8,18),new Point(8,12),new Point(12,12),new Point(12,18),new Point(17,18),new Point(17,8)});break;
            case "saved":
                g.DrawRectangle(p,1,3,18,12);g.DrawLine(p,10,15,10,18);g.DrawLine(p,6,18,14,18);break;
            case "boot":
                g.DrawArc(p,2,3,16,16,-60,300);g.DrawLine(p,10,1,10,9);break;
            case "secure":
                g.DrawPolygon(p,new[]{new Point(10,1),new Point(18,4),new Point(17,12),
                    new Point(14,16),new Point(10,19),new Point(6,16),new Point(3,12),new Point(2,4)});
                g.DrawLines(p,new[]{new Point(6,9),new Point(9,12),new Point(14,7)});break;
            case "tools":
                foreach(int i in new[]{2,12}) foreach(int j in new[]{2,12})g.DrawRectangle(p,i,j,6,6);
                break;
            case "help":
                g.DrawEllipse(p,1,1,18,18);g.DrawArc(p,7,5,6,6,180,265);g.DrawLine(p,10,11,10,12);g.DrawLine(p,10,15,10,15.3f);break;
            case "arrow":
                g.DrawLine(p,2,10,17,10);g.DrawLine(p,11,4,17,10);g.DrawLine(p,11,16,17,10);break;
            case "check":
                g.DrawLine(p,2,10,8,16);g.DrawLine(p,8,16,18,4);break;
            case "disc":
                g.DrawEllipse(p,1,1,18,18);g.DrawEllipse(p,7,7,6,6);g.DrawArc(p,4,4,12,12,190,60);break;
            }
        }
        g.Restore(state);
    }
    internal enum Style { Normal, Primary, Link, Menu, Selected, Danger, Remove }
    internal sealed class ActionButton : Button {
        internal Style Looks;
        internal string Symbol;
        bool hot,down;
        internal ActionButton() { FlatStyle=FlatStyle.Flat; FlatAppearance.BorderSize=0; UseVisualStyleBackColor=false; DoubleBuffered=true; }
        protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e);hot=true;Invalidate(); }
        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e);hot=down=false;Invalidate(); }
        protected override void OnMouseDown(MouseEventArgs e) { base.OnMouseDown(e);down=true;Invalidate(); }
        protected override void OnMouseUp(MouseEventArgs e) { base.OnMouseUp(e);down=false;Invalidate(); }
        protected override void OnPaint(PaintEventArgs e) {
            bool nav=Looks==Style.Menu||Looks==Style.Selected;
            Color fg=Ink,bg=White;
            switch(Looks) {
                case Style.Primary:bg=down?Hex(0x2cc5a1):hot?Hex(0x7df2d3):Bright;break;
                case Style.Danger:fg=Rust;bg=hot?Warn:White;break;
                case Style.Remove:fg=White;bg=hot?Hex(0xab3115):Rust;break;
                case Style.Menu:bg=hot?Hex(0x1d354d):Dark;fg=hot?White:Hex(0xc4d2df);break;
                case Style.Selected:bg=Hex(0x173e45);fg=Bright;break;
                case Style.Link:bg=hot?Soft:Parent.BackColor;fg=Teal;break;
                default:bg=hot?Soft:White;break;
            }
            if(!Enabled) {bg=nav?Dark:Hex(0xe4eaf0);fg=nav?Hex(0x96aabc):Muted;}
            var g=e.Graphics;
            g.Clear(Parent.BackColor);
            int w=Width-1,h=Height-1;
            using(var outline=new GraphicsPath()){
                outline.AddArc(0,0,12,12,180,90);
                outline.AddArc(w-12,0,12,12,270,90);
                outline.AddArc(w-12,h-12,12,12,0,90);
                outline.AddArc(0,h-12,12,12,90,90);
                outline.CloseFigure();
                g.SmoothingMode=SmoothingMode.AntiAlias;
                using(var b=new SolidBrush(bg))g.FillPath(b,outline);
                if(Looks==Style.Normal || Looks==Style.Danger)using(var pen=new Pen(Looks==Style.Danger?Hex(0xe2b7a8):hot?Teal:Hex(0xc8d5df)))g.DrawPath(pen,outline);
            }
            const TextFormatFlags measure=TextFormatFlags.SingleLine|TextFormatFlags.NoPrefix|TextFormatFlags.NoPadding;
            const int inset=8, iconSize=20, gap=8;
            int left=inset;
            bool icon=!String.IsNullOrEmpty(Symbol);
            if(icon) {
                // Windows GDI can return the width of an ellipsis when measuring
                // with EndEllipsis in an empty rectangle. Center the full run.
                int label=TextRenderer.MeasureText(g,Text,Font,new Size(32767,32767),measure).Width;
                int iconX=nav?14:Math.Max(inset,(Width-iconSize-gap-label)/2);
                Icon(g,Symbol,iconX,(Height-iconSize)/2,fg);
                left=iconX+iconSize+gap;
            }
            TextRenderer.DrawText(g,Text,Font,new Rectangle(left,0,Math.Max(0,Width-left-inset),Height),fg,
                measure|TextFormatFlags.VerticalCenter|TextFormatFlags.EndEllipsis|
                (icon?TextFormatFlags.Left:TextFormatFlags.HorizontalCenter));
            if(Focused && ShowFocusCues) ControlPaint.DrawFocusRectangle(g,new Rectangle(4,4,w-8,h-8),fg,bg);
        }
    }
    internal static ActionButton Button(Control parent,string title,int x,int y,int w,EventHandler action,
                                       Style style=Style.Normal,string symbol=null,int height=42) {
        var b=new ActionButton {Text=title,AccessibleName=title,Symbol=symbol,Looks=style,Font=Face(14,true),
            Cursor=Cursors.Hand,BackColor=parent.BackColor};
        b.SetBounds(x,y,w,height);b.Click+=action;parent.Controls.Add(b);
        return b;
    }

    // All prompts have a real cancel path. No alternative is selected by dismissal.
    internal static Form Window(string title,int height,string badge=null) {
        var f=new Form {Text="Unsplit",AutoScaleMode=AutoScaleMode.None,
            ClientSize=new Size(650,height),FormBorderStyle=FormBorderStyle.FixedDialog,
            StartPosition=FormStartPosition.CenterScreen,MaximizeBox=false,MinimizeBox=false,BackColor=White,
            Font=Face(14),AccessibleName=title};
        var bar=Block(f,0,0,650,70,Dark);
        bar.Paint+=delegate(object s,PaintEventArgs e){ Logo(e.Graphics,29,18,34); };
        Text(bar,"Unsplit",74,0,205,70,23,true,White);
        Text(bar,badge??Release,350,0,269,70,13,true,Bright).TextAlign=ContentAlignment.MiddleRight;
        Text(f,title,30,88,590,42,24,true);
        Block(f,0,height-84,650,1,Rule).Anchor=AnchorStyles.Left|AnchorStyles.Bottom;
        return f;
    }
    internal static void Dismiss(Form form,string name="Cancel") {
        var b=Button(form,name,30,form.ClientSize.Height-63,130,null);
        b.DialogResult=DialogResult.Cancel;form.CancelButton=b;b.TabIndex=0;form.ActiveControl=b;
    }
    internal static bool Ask(string title,string message,string action,bool destructive=false,string detail=null) {
        using(var f=Window(title,500)) {
            var text=Paragraph(f,message,30,142,590);
            int bottom=text.Bottom;
            if(!String.IsNullOrEmpty(detail)){
                var panel=Block(f,30,bottom+22,590,90,Page,true);
                var meta=Paragraph(panel,detail,16,16,558,14,Muted);
                panel.Height=meta.Bottom+16;
                bottom=panel.Bottom;
            }
            f.ClientSize=new Size(650,bottom+32+84);
            if(action!=null) {
                Button(f,action,388,f.ClientSize.Height-63,232,null,destructive?Style.Remove:Style.Primary).DialogResult=DialogResult.OK;
                Dismiss(f);
            } else {
                var b=Button(f,"Close",450,f.ClientSize.Height-63,170,null,Style.Primary);
                b.DialogResult=DialogResult.Cancel; f.CancelButton=b;
            }
            return f.ShowDialog()==DialogResult.OK;
        }
    }
}
