"""Container entrypoint: require persistent mount, repair ownership, run one non-root worker."""
import os,sys
from pathlib import Path

UID=GID=10001

def is_mount(path):
    if os.path.ismount(path):return True
    # Linux bind mounts may share a device number with their parent.
    try:
        return any(line.split()[4]==str(path) for line in Path("/proc/self/mountinfo").read_text().splitlines())
    except (OSError,IndexError):return False

def main():
    state=Path(os.environ.get("STATE_DIR","/data")).resolve()
    # Container supports exactly one dedicated volume; prevent accidental writes elsewhere.
    if state!=Path("/data"):raise SystemExit("Container STATE_DIR must be /data")
    if os.environ.get("REQUIRE_PERSISTENT_STATE","true").lower() in ("1","true","yes") and not is_mount(state):
        raise SystemExit("Mount persistent storage at /data (database, journal and encryption key).")
    state.mkdir(parents=True,exist_ok=True)
    if os.geteuid()==0:
        os.chown(state,UID,GID)
        for name in ("encryption.key","pilot.sqlite","pilot.sqlite-wal","pilot.sqlite-shm"):
            p=state/name
            if p.is_symlink():raise SystemExit("Unexpected symlink in state directory")
            if p.exists():os.chown(p,UID,GID)
        os.setgroups([]);os.setgid(GID);os.setuid(UID)
    if not os.access(state,os.W_OK):raise SystemExit("State volume is not writable by app user")
    port=int(os.environ.get("PORT","8000"))
    if not 1<=port<=65535:raise SystemExit("Invalid port")
    os.execv(sys.executable,[sys.executable,"-m","uvicorn","app.main:app","--host","0.0.0.0","--port",str(port),"--workers","1","--no-access-log"])

if __name__=="__main__":main()
