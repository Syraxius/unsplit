"""Copy a stopped GPT VM to a separate qualification image, entirely inside QEMU."""
import argparse
import fcntl
import os
from pathlib import Path
import stat

from vm import convert_open, GIB, preflight


def convert(image, guest, parent, *, vendor_test=False):
    preflight()
    with os.fdopen(os.open(image,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as src:
        info=os.fstat(src.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.getuid()
                or not 16*GIB<=info.st_size<=128*GIB or info.st_size%512):
            raise ValueError('Use an owned, stopped raw VM disk')
        fcntl.flock(src,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return convert_open(src, parent, guest, vendor_test=vendor_test)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('disk',type=Path)
    p.add_argument('guest',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    convert(args.disk,args.guest,args.output)
