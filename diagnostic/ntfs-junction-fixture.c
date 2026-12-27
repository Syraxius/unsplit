/* Synthetic NTFS volume only. Build a Windows-style junction with two names. */
#include <stdlib.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <sys/stat.h>
#include <errno.h>
#include <ntfs-3g/volume.h>
#include <ntfs-3g/inode.h>
#include <ntfs-3g/dir.h>
#include <ntfs-3g/reparse.h>
#include <ntfs-3g/unistr.h>

#define REQUIRE(x) do { if (!(x)) { perror(#x); return 1; } } while(0)
int main(void) {
    struct stat st;
    REQUIRE(!lstat("synthetic.ntfs", &st) && S_ISREG(st.st_mode) &&
            st.st_nlink == 1 && st.st_size == (512LL << 20));
    ntfs_volume *v=ntfs_mount("synthetic.ntfs", NTFS_MNT_EXCLUSIVE);
    REQUIRE(v);
    ntfs_inode *root=ntfs_inode_open(v, FILE_root);
    REQUIRE(root);
    ntfschar *name=NULL;
    int len=ntfs_mbstoucs("Documents and Settings", &name);
    REQUIRE(len>0);
    ntfs_inode *j=ntfs_create(root,0,name,len,S_IFDIR);
    REQUIRE(j);
    free(name);
    uint64_t id=j->mft_no;
    /* IO_REPARSE_TAG_MOUNT_POINT, substitute and display names. */
    const struct {
        uint32_t tag;
        uint16_t size, reserved, off, sublen, display, displaylen;
        uint16_t names[22];
    } data={0xa0000003,52,0,0,24,26,16,
            {'\\','?','?','\\','C',':','\\','U','s','e','r','s',0,'C',':','\\','U','s','e','r','s',0}};
    REQUIRE(ntfs_set_ntfs_reparse_data(j,(const char *)&data,sizeof(data),0)==0);
    REQUIRE(!ntfs_set_ntfs_dos_name(j,root,"DOCUME~1",8,0));
    j=ntfs_inode_open(v,id);
    REQUIRE(j);
    /* Only reproduce this discrepancy in the newly created test record. */
    REQUIRE(le16_to_cpu(j->mrec->link_count)==2);
    j->mrec->link_count=cpu_to_le16(1);
    ntfs_inode_mark_dirty(j);
    REQUIRE(!ntfs_inode_close(j));
    REQUIRE(!ntfs_umount(v,0));
    return 0;
}
