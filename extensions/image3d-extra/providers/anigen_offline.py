"""Linux-only, single-GPU launcher: apply kernel network filter, then pinned AniGen CLI."""
import ctypes
import ctypes.util
import errno
import os
from pathlib import Path
import runpy
import socket
import sys

def no_internet():
    lib=ctypes.util.find_library('seccomp')
    if not lib:raise RuntimeError('AniGen requires Linux libseccomp: refusing to run without network isolation')
    c=ctypes.CDLL(lib,use_errno=True)
    class Match(ctypes.Structure):
        _fields_=[('arg',ctypes.c_uint),('op',ctypes.c_uint),('a',ctypes.c_uint64),('b',ctypes.c_uint64)]
    c.seccomp_init.argtypes=[ctypes.c_uint32];c.seccomp_init.restype=ctypes.c_void_p
    c.seccomp_load.argtypes=[ctypes.c_void_p];c.seccomp_release.argtypes=[ctypes.c_void_p]
    c.seccomp_rule_add_array.argtypes=[ctypes.c_void_p,ctypes.c_uint32,ctypes.c_int,ctypes.c_uint,ctypes.POINTER(Match)]
    c.seccomp_syscall_resolve_name.argtypes=[ctypes.c_char_p]
    ctx=c.seccomp_init(0x7fff0000)
    if not ctx:raise RuntimeError('Unable to create kernel network filter')
    try:
        for fam in (socket.AF_INET,socket.AF_INET6):
            m=Match(0,4,fam,0)
            if c.seccomp_rule_add_array(ctx,0x00050000|errno.EACCES,c.seccomp_syscall_resolve_name(b'socket'),1,ctypes.byref(m)):
                raise RuntimeError('Failed network rule')
        if c.seccomp_load(ctx):raise RuntimeError('Failed kernel network filter')
    finally:c.seccomp_release(ctx)
    # These are immediately refused by the kernel without sending any data.
    for fam in (socket.AF_INET,socket.AF_INET6):
        try:s=socket.socket(fam);s.close()
        except PermissionError:continue
        raise RuntimeError('Network filter not active')

if __name__=='__main__':
    no_internet()
    repo=Path.cwd()
    if len(sys.argv)<2 or Path(sys.argv[1])!=repo/'example.py' or not (repo/'ckpts').is_dir():raise SystemExit('Invalid staged AniGen entry')
    os.environ.update(TORCH_HOME=str(repo/'.xce-torch'),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    sys.path.insert(0,str(repo));sys.argv=sys.argv[1:]
    runpy.run_path(str(repo/'example.py'),run_name='__main__')
