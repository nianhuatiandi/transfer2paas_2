"""One writer per output directory; no model stages."""
import os
from contextlib import contextmanager

@contextmanager
def run_lock(root):
    # OS locks release on process exit, including crashes. Each run writes shared media and final tables.
    with (root/".run.lock").open("a+b") as handle:
        handle.seek(0,2)
        if not handle.tell():
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Another process is writing this run directory: "+str(root)) from exc
        yield
