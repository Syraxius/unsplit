/* Only used in one-shot startup images with Windows as the default. A Windows
 * request, a subsequent shutdown and independent volume probes are required.
 * Windows registry layout is version-dependent. Unknowns always stop boot. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <hivex.h>
#include <linux/openat2.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define REQUIRE(test, reason) do { if (!(test)) { \
    fprintf(stderr, "Unsplit    %s\n", reason); exit(1); } } while (0)
#define TICKS 10000000LL

static int regular(int dir, const char *name, size_t min, size_t max) {
    struct open_how opt = { .flags=O_RDONLY|O_CLOEXEC|O_NONBLOCK,
        .resolve=RESOLVE_BENEATH|RESOLVE_NO_SYMLINKS|RESOLVE_NO_XDEV };
    int fd = syscall(SYS_openat2, dir, name, &opt, sizeof opt);
    struct stat st;
    REQUIRE(fd >= 0 && !fstat(fd,&st) && S_ISREG(st.st_mode) && st.st_nlink == 1 &&
            (uint64_t)st.st_size >= min && (uint64_t)st.st_size <= max,
            "Missing or ambiguous Windows shutdown evidence.");
    return fd;
}

static hive_h *registry(int dir, const char *path) {
    int fd = regular(dir,path,4096,1ULL<<30);
    unsigned char header[12];
    REQUIRE(read(fd,header,sizeof header)==sizeof header &&
            !memcmp(header,"regf",4) && !memcmp(header+4,header+8,4),
            "Windows registry needs recovery.");
    char name[64];
    snprintf(name,sizeof name,"/proc/self/fd/%d",fd);
    hive_h *h=hivex_open(name,0);
    close(fd);
    REQUIRE(h && hivex_root(h),"Cannot verify Windows registry.");
    return h;
}

static hive_node_h child(hive_h *h,hive_node_h parent,const char *name) {
    hive_node_h node=hivex_node_get_child(h,parent,name);
    if (!node) {
        fprintf(stderr,"Unsplit    Cannot verify Windows registry key %s.\n",name);
        exit(1);
    }
    return node;
}

static void not_pending(hive_h *h,hive_node_h key,const char *name) {
    errno=0;
    REQUIRE(!hivex_node_get_child(h,key,name) && !errno,
            "Finish Windows updates before switching to Linux.");
}

static int zone_dword(hive_h *h,hive_node_h zone,const char *name,int optional) {
    errno=0;
    hive_value_h v=hivex_node_get_value(h,zone,name);
    if (!v && optional && !errno) return 0;
    hive_type type;
    size_t len;
    REQUIRE(v && !hivex_value_type(h,v,&type,&len) && type==hive_t_REG_DWORD && len==4,
            "Missing or invalid Windows clock policy.");
    errno=0;
    int value=hivex_value_dword(h,v);
    REQUIRE(!errno,"Cannot read the Windows clock policy.");
    return value;
}

static int64_t shutdown_time(int dir, int *bias, int *utc) {
    hive_h *h=registry(dir,"Windows/System32/config/SYSTEM");
    hive_value_h v=hivex_node_get_value(h,child(h,hivex_root(h),"Select"),"Current");
    REQUIRE(v,"No active Windows control set.");
    int set=hivex_value_dword(h,v);
    REQUIRE(set>0 && set<1000,"Invalid Windows control set.");
    char code[32];
    snprintf(code,sizeof code,"ControlSet%03d",set);
    hive_node_h control=child(h,child(h,hivex_root(h),code),"Control");
    hive_node_h zone=child(h,control,"TimeZoneInformation");
    *utc=zone_dword(h,zone,"RealTimeIsUniversal",1);
    REQUIRE(*utc==0 || *utc==1,"Unknown Windows RTC convention.");
    *bias=*utc?0:zone_dword(h,zone,"ActiveTimeBias",0);
    REQUIRE(*bias>=-14*60 && *bias<=14*60,"Invalid Windows time zone.");
    v=hivex_node_get_value(h,child(h,control,"Windows"),"ShutdownTime");
    REQUIRE(v,"Missing Windows shutdown time.");
    hive_type t;
    size_t len;
    char *data=hivex_value_value(h,v,&t,&len);
    REQUIRE(data && t==hive_t_REG_BINARY && len==8,"Invalid Windows shutdown time.");
    int64_t result;
    memcpy(&result,data,8); /* x86-64, FILETIME */
    free(data);
    REQUIRE(!hivex_close(h),"Cannot close Windows system hive.");
    return result;
}

static void updates(int dir) {
    hive_h *h=registry(dir,"Windows/System32/config/SOFTWARE");
    hive_node_h ms=child(h,hivex_root(h),"Microsoft");
    hive_node_h ver=child(h,child(h,ms,"Windows"),"CurrentVersion");
    hive_node_h servicing=child(h,ver,"Component Based Servicing");
    not_pending(h,servicing,"RebootPending");
    not_pending(h,servicing,"RebootInProgress");
    not_pending(h,servicing,"PackagesPending");
    hive_node_h wu=child(h,ver,"WindowsUpdate");
    not_pending(h,child(h,wu,"Auto Update"),"RebootRequired");
    REQUIRE(!hivex_close(h),"Cannot close Windows software hive.");
}

int main(int argc,char **argv) {
    int repeat=argc==5 && !strcmp(argv[4],"--repeat");
    REQUIRE((argc==4 || repeat) && strlen(argv[2])==36 && strlen(argv[3])==32 &&
            strspn(argv[3],"0123456789abcdef")==32,"Invalid boot identity.");
    int dir=open(argv[1],O_DIRECTORY|O_NOFOLLOW|O_RDONLY|O_CLOEXEC);
    REQUIRE(dir>=0,"Windows volume unavailable.");
    char path[80],prefix[90],buf[160],journal[160];
    int len=snprintf(prefix,sizeof prefix,"Unsplit-2 %s %s ",argv[2],argv[3]);
    int size=len+63;
    snprintf(path,sizeof path,"UnsplitOS-%s/restart.req",argv[3]);
    int fd=regular(dir,path,size,size);
    REQUIRE(read(fd,buf,sizeof buf)==size && !memcmp(buf,prefix,len) && buf[size-1]=='\n',
            "Wrong Windows restart request.");
    close(fd);
    snprintf(path,sizeof path,"UnsplitOS-%s/switch",argv[3]);
    fd=regular(dir,path,size,size);
    REQUIRE(read(fd,journal,sizeof journal)==size && !memcmp(buf,journal,size),
            "Restart request does not match the pending switch.");
    close(fd);
    buf[size-1]=0;
    const char *p=buf+len;
    const char *hex="0123456789abcdef";
    REQUIRE(strspn(p,"0123456789")==18 && p[18]==' ' &&
            strspn(p+19,hex)==32 && strspn(p+19,"0")<32 && p[51]==' ' &&
            p[52]=='0' && p[53]=='1' && strspn(p+54,hex)==2 && p[56]==' ',
            "Invalid restart time or switch ID.");
    int64_t requested=strtoll(p,NULL,10);
    int bias,utc;
    int64_t closed=shutdown_time(dir,&bias,&utc);
    char policy[16];
    snprintf(policy,sizeof policy,"%c%+04d",utc?'U':'L',bias);
    REQUIRE(!strcmp(p+57,policy),"Windows clock policy changed. Restart from Windows.");
    REQUIRE(requested>11644473600LL*TICKS && closed>requested && closed-requested<=300*TICKS,
            "Windows must finish a new restart requested by Unsplit.");
    updates(dir);
    close(dir);

    /* Only the first read sees the raw RTC. Before trial-clock runs, seal
     * the exact validated evidence in the private initramfs. A slow fsck or
     * the subsequent local-to-UTC adjustment must not reopen the time window. */
    char evidence[224], saved[224];
    int n=snprintf(evidence,sizeof evidence,"%s %lld\n",buf,(long long)closed);
    REQUIRE(n>0 && n<(int)sizeof evidence,"Invalid restart evidence.");
    if (!repeat) {
        time_t raw=time(NULL);
        int64_t age=(int64_t)raw+bias*60+11644473600LL-closed/TICKS;
        REQUIRE(raw!=(time_t)-1 && age>=-5 && age<=300,
                "Restart request expired. Start the switch again from Windows.");
        REQUIRE(write(STDOUT_FILENO,evidence,n)==n,"Cannot save restart evidence.");
    } else {
        REQUIRE(read(STDIN_FILENO,saved,sizeof saved)==n && !memcmp(evidence,saved,n),
                "Windows shutdown evidence changed during startup.");
    }
    fputs("Unsplit    Windows shutdown verified.\n",stderr);
    return 0;
}
