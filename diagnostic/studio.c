/* USB 05. Unprivileged X11 client. Its wallpaper is the persistence sample. */
#define _GNU_SOURCE
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <cairo/cairo-xlib.h>
#include <fcntl.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define W 4096
#define H 2048
#define TAU 6.283185307179586
static uint32_t pixels[H][W];
static const struct sky {
    const char *name;
    unsigned zenith, horizon, sun, far, near, ink;
} skies[] = {
    {"Lagoon", 0x072442, 0x5ce1cb, 0xecffe9, 0x2793a2, 0x0c596c, 0x051e38},
    {"Ember", 0x391c52, 0xffa378, 0xffefb0, 0xd85858, 0x762c55, 0x1e173b},
    {"Iris", 0x18154c, 0xc196f8, 0xffede7, 0x8054cb, 0x433287, 0x101134},
};

static void require(bool ok) {
    if (!ok) { fprintf(stderr, "Studio check failed\n"); exit(1); }
}
#define RGB(v) (((v)>>16)&255)/255., (((v)>>8)&255)/255., ((v)&255)/255.
static double noise(void) { return (double)rand()/RAND_MAX; }

static void gradient(cairo_t *c, double a, double b, unsigned top, unsigned base) {
    cairo_pattern_t *p = cairo_pattern_create_linear(0,a,0,b);
    cairo_pattern_add_color_stop_rgb(p,0,RGB(top));
    cairo_pattern_add_color_stop_rgb(p,1,RGB(base));
    cairo_set_source(c,p);
    cairo_pattern_destroy(p);
}

static void scene(cairo_surface_t *s, int index, unsigned seed) {
    const struct sky *sky = &skies[index];
    cairo_t *c = cairo_create(s);
    cairo_scale(c,W/1600.,H/800.);
    srand(seed);
    gradient(c,0,505,sky->zenith,sky->horizon);
    cairo_paint(c);
    for (int i=0; i<820; i++) {
        double x=1600*noise(), y=420*noise(), r=.18+pow(noise(),6)*1.45;
        cairo_set_source_rgba(c,1,1,1,.12+noise()*.65);
        cairo_arc(c,x,y,r,0,TAU);
        cairo_fill(c);
    }
    for (int i=12; i>=0; i--) {
        cairo_set_source_rgba(c,RGB(sky->sun),i?.029:1.);
        cairo_arc(c,1060,310,111+i*13,0,TAU);
        cairo_fill(c);
    }
    for (int i=0; i<5; i++) {
        double x=1070+noise()*350, y=50+noise()*150;
        cairo_move_to(c,x,y);
        cairo_rel_line_to(c,-70,-30);
        cairo_rel_line_to(c,69,32);
        cairo_set_source_rgba(c,1,1,1,.48);
        cairo_fill(c);
    }
    /* Overlapping ridgelines, with a lake between the peaks and foreground. */
    for (int k=0; k<6; k++) {
        if (k==3) {
            gradient(c,502,780,sky->horizon,sky->near);
            cairo_rectangle(c,0,502,1600,300);
            cairo_fill(c);
            for (int i=0; i<1350; i++) {
                double y=noise();
                double x=i<700?1060+(noise()-.5)*(210+300*y):noise()*1600;
                cairo_set_source_rgba(c,RGB(sky->sun),noise()*(i<700?.40:.18));
                cairo_rectangle(c,x,502+y*220,1+noise()*52,.4+1.2*y);
                cairo_fill(c);
            }
        }
        double phase=noise()*TAU;
        for (int x=0; x<=1600; x+=2) {
            double y=(k<3?370+58*k:539+75*(k-3)) + 50*sin(.006*x+phase) +
                32*cos(.014*x+k)+ 8*sin(.053*x+phase)+4*cos(.081*x)+noise()*3;
            if (k>=3) y+=146*exp(-pow((x-1040.)/340,2));
            if (!x) cairo_move_to(c,x,y);
            else cairo_line_to(c,x,y);
        }
        cairo_line_to(c,1600,800);
        cairo_line_to(c,0,800);
        if (k<3) gradient(c,290+70*k,610, k==0?sky->far:sky->near, k==2?sky->far:sky->horizon);
        else gradient(c,418+47*k,800, k==3?sky->near:sky->ink, sky->ink);
        cairo_fill(c);
    }
    require(cairo_status(c)==CAIRO_STATUS_SUCCESS);
    cairo_destroy(c);
    cairo_surface_flush(s);
    pixels[0][0]=sky->zenith;
    cairo_surface_mark_dirty(s);
}

static void file(bool save) {
    int fd = open("/home/sample", O_NOFOLLOW | (save ? O_CREAT|O_EXCL|O_WRONLY : O_RDONLY), 0600);
    struct stat st;
    require(fd>=0 && !fstat(fd,&st) && S_ISREG(st.st_mode) && st.st_nlink==1 &&
            st.st_uid==1000 && st.st_size==(save?0:(off_t)sizeof pixels));
    for (size_t i=0; i<sizeof pixels;) {
        unsigned char *p=(unsigned char *)pixels+i;
        ssize_t n=save?write(fd,p,sizeof pixels-i):read(fd,p,sizeof pixels-i);
        require(n>0);
        i+=n;
    }
    require((!save || !fsync(fd)) && !close(fd));
}

static void text(cairo_t *c, int x, int y, int size, unsigned color, const char *s, bool bold) {
    cairo_select_font_face(c,"DejaVu Sans",CAIRO_FONT_SLANT_NORMAL,
                           bold?CAIRO_FONT_WEIGHT_BOLD:CAIRO_FONT_WEIGHT_NORMAL);
    cairo_set_font_size(c,size);
    cairo_set_source_rgb(c,RGB(color));
    cairo_move_to(c,x,y);
    cairo_show_text(c,s);
}

static void panel(cairo_surface_t *window, double scale, bool first, int choice, int left) {
    cairo_t *c=cairo_create(window);
    cairo_scale(c,scale,scale);
    cairo_set_source_rgb(c,RGB(0x0b1729));
    cairo_paint(c);
    text(c,28,39,14,0x75efe2,first?"UNSPLIT    /    FIRST BOOT":"UNSPLIT    /    READ-ONLY BOOT",true);
    text(c,28,88,32,0xf2f6ff,left?"Pick your sky":skies[choice].name,true);
    text(c,28,121,17,0xccdbec,left?"Press a number key to save it.":first?
        "Saved on USB. Look for this sky":"Loaded from the previous boot.",false);
    if (left) {
        for (int i=0; i<3; i++) {
            int x=28+i*123;
            gradient(c,143,199,skies[i].far,skies[i].near);
            cairo_rectangle(c,x,143,113,56);
            cairo_fill(c);
            char label[30];
            snprintf(label,sizeof label,"%d  %s",i+1,skies[i].name);
            text(c,x+12,176,15,0xffffff,label,true);
        }
        char timer[60];
        snprintf(timer,sizeof timer,"Lagoon saves automatically in %d s",left);
        text(c,28,233,15,0xa1b8cb,timer,false);
    } else {
        text(c,28,148,17,0xccdbec,first?"on the next boot.":"The USB is mounted read-only.",false);
        text(c,28,199,15,0x75efe2,"4096 × 2048    /    32 MiB",true);
        text(c,28,233,15,0xa1b8cb,"Wait for the final result screen.",false);
    }
    require(cairo_status(c)==CAIRO_STATUS_SUCCESS);
    cairo_destroy(c);
    cairo_surface_flush(window);
}

/* Check 06 only sends a selection to PID 1. It has no writable access
   to the outer volume. The workload runs after X has stopped. */
static void workload(cairo_surface_t *window, double scale, int choice, int left, bool chosen) {
    cairo_t *c=cairo_create(window);
    cairo_scale(c,scale,scale);
    cairo_set_source_rgb(c,RGB(0x0b1729));
    cairo_paint(c);
    text(c,28,38,14,0x75efe2,"UNSPLIT    /    SHARED SPACE    /    06",true);
    text(c,28,83,29,0xf2f6ff,left?"Pick the Linux load":"Workload selected",true);
    char label[80];
    if (left) {
        text(c,28,117,16,0xccdbec,"Press 1, 2 or 3. NTFS gets the rest.",false);
        for (int i=0; i<3; i++) {
            int x=28+i*123;
            gradient(c,137,189,skies[i].far,skies[i].near);
            cairo_rectangle(c,x,137,113,52);
            cairo_fill(c);
            snprintf(label,sizeof label,"%d   %d MiB",i+1,64+i*16);
            text(c,x+14,168,15,0xffffff,label,true);
        }
        snprintf(label,sizeof label,"192 MiB total. Option 1 starts in %d s.",left);
        text(c,28,229,15,0xa1b8cb,label,false);
    } else {
        int mib=64+16*choice;
        snprintf(label,sizeof label,"Option %d    /    %s",choice+1,chosen?"Keyboard":"Timer");
        text(c,28,118,17,0x75efe2,label,true);
        snprintf(label,sizeof label,"Linux   %d MiB      NTFS   %d MiB",mib,192-mib);
        text(c,28,155,18,0xf2f6ff,label,true);
        text(c,28,201,15,0xccdbec,"Next we test a 40 MiB reserve on USB.",false);
        text(c,28,228,15,0xa1b8cb,"Wait for the final result screen.",false);
    }
    require(cairo_status(c)==CAIRO_STATUS_SUCCESS);
    cairo_destroy(c);
    cairo_surface_flush(window);
}

static void wallpaper(Display *d, Window root, int w, int h, cairo_surface_t *image) {
    Pixmap pixmap=XCreatePixmap(d,root,w,h,DefaultDepth(d,0));
    cairo_surface_t *wall=cairo_xlib_surface_create(d,pixmap,DefaultVisual(d,0),w,h);
    cairo_t *c=cairo_create(wall);
    double scale=fmax((double)w/W,(double)h/H);
    cairo_translate(c,(w-W*scale)/2,(h-H*scale)/2);
    cairo_scale(c,scale,scale);
    cairo_set_source_surface(c,image,0,0);
    cairo_paint(c);
    require(cairo_status(c)==CAIRO_STATUS_SUCCESS);
    cairo_destroy(c);
    cairo_surface_destroy(wall);
    XSetWindowBackgroundPixmap(d,root,pixmap);
    XClearWindow(d,root);
    XFreePixmap(d,pixmap);
}

static double now(void) {
    struct timespec t;
    require(!clock_gettime(CLOCK_MONOTONIC,&t));
    return t.tv_sec+t.tv_nsec*1e-9;
}

int main(int argc, char **argv) {
    require(getuid()==1000 && argc==2);
    bool share=!strcmp(argv[1],"S");
    bool first=share || !strcmp(argv[1],"A");
    require(first || !strcmp(argv[1],"B"));
    Display *d=XOpenDisplay(NULL);
    require(d!=NULL);
    Window root=DefaultRootWindow(d);
    int w=DisplayWidth(d,0), h=DisplayHeight(d,0), choice=0;
    unsigned seed=0;
    require(w>=800 && h>=600);
    cairo_surface_t *image=cairo_image_surface_create_for_data((unsigned char *)pixels,
                                         CAIRO_FORMAT_RGB24,W,H,W*4);
    if (first) {
        require(getrandom(&seed,sizeof seed,0)==sizeof seed);
        scene(image,0,seed);
    } else {
        file(false);
        cairo_surface_mark_dirty(image);
        while (choice<3 && pixels[0][0]!=skies[choice].zenith) choice++;
        require(choice<3);
    }
    wallpaper(d,root,w,h,image);
    double scale=fmin(w/1180.,h/700.);
    XSizeHints hints={.flags=USPosition|PMinSize|PMaxSize,.x=w/20,.y=h/10};
    hints.min_width=hints.max_width=420*scale;
    hints.min_height=hints.max_height=264*scale;
    Window win=XCreateSimpleWindow(d,root,hints.x,hints.y,hints.min_width,hints.min_height,0,0,0x0b1729);
    XStoreName(d,win,share?"Unsplit Shared Space":"Unsplit Studio");
    XSetWMNormalHints(d,win,&hints);
    XSelectInput(d,win,ExposureMask|KeyPressMask|StructureNotifyMask);
    XMapRaised(d,win);
    cairo_surface_t *view=cairo_xlib_surface_create(d,win,DefaultVisual(d,0),hints.min_width,hints.min_height);
    bool ready=false, chosen=false, mapped=false;
    double start=now();
    int last=-1;
    for (;;) {
        bool redraw=false;
        while (XPending(d)) {
            XEvent ev;
            XNextEvent(d,&ev);
            if (ev.type==Expose || ev.type==MapNotify) mapped=redraw=true;
            if (ev.type==MapNotify) XSetInputFocus(d,win,RevertToParent,CurrentTime);
            if (ev.type==KeyPress && first && !ready && !chosen) {
                KeySym key=XLookupKeysym(&ev.xkey,0);
                if (key>=XK_1 && key<=XK_3) { choice=key-XK_1; chosen=true; }
            }
        }
        require(now()-start<92);
        int left=first && !chosen?(int)ceil(fmax(0.,start+30-now())):0;
        if (mapped && !left && !ready) {
            if (first) {
                if (choice) scene(image,choice,seed);
                wallpaper(d,root,w,h,image);
                if (!share) file(true);
            }
            printf("Studio %s %s %s\n",argv[1],skies[choice].name,chosen?"keyboard":first?"timer":"disk");
            fflush(stdout);
            ready=true;
            int fd=open("/tmp/studio/ready",O_CREAT|O_EXCL|O_WRONLY,0600);
            char mode[]={chosen?'K':first?'T':'D', '1'+choice};
            int count=share?2:1;
            require(fd>=0 && write(fd,mode,count)==count && !close(fd));
        }
        if (mapped && (redraw || left!=last)) {
            if (share) workload(view,scale,choice,left,chosen);
            else panel(view,scale,first,choice,left);
            last=left;
            XSync(d,False);
        }
        if (ready && !access("/tmp/studio/done",F_OK)) break;
        usleep(50000);
    }
    cairo_surface_destroy(view);
    cairo_surface_destroy(image);
    XCloseDisplay(d);
    return 0;
}
