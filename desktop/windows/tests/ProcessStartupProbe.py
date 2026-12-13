"""Single bounded Windows -V probe. Diagnostic only; no acceptance budget changes."""
import ctypes, datetime, json, os, pathlib, subprocess, sys, threading, time
out = pathlib.Path(sys.argv[1])
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
sid = ctypes.c_ulong()
k32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid))
state = {"diagnosticOnly": True, "deadlineSeconds": 35, "startedUtc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "parentPid": os.getpid(), "parentParentPid": os.getppid(), "sessionId": sid.value, "executable": sys.executable, "version": sys.version, "argv": [sys.executable, "-V"], "events": [], "samples": []}
def save():
    out.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
def event(name, **kw):
    state["events"].append({"name": name, "seconds": time.perf_counter()-t0, **kw}); save()
t0 = time.perf_counter()
event("beforePopen")
p = subprocess.Popen([sys.executable, "-V"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
event("popenReturned", childPid=p.pid)
streams = {"stdout": bytearray(), "stderr": bytearray()}
def reader(name, stream):
    while True:
        b = stream.read(1)
        if not b: break
        if not streams[name]: event("firstByte", stream=name)
        streams[name].extend(b)
threads=[threading.Thread(target=reader,args=(name,getattr(p,name)),daemon=True) for name in streams]
for t in threads: t.start()
class FT(ctypes.Structure):
    _fields_=[("lo",ctypes.c_ulong),("hi",ctypes.c_ulong)]
def cpu():
    fs=[FT() for _ in range(4)]
    if not k32.GetProcessTimes(ctypes.c_void_p(int(p._handle)), *[ctypes.byref(f) for f in fs]): return None
    return sum((f.hi<<32)+f.lo for f in fs[2:])/10000000
while p.poll() is None and time.perf_counter()-t0<35:
    state["samples"].append({"seconds":time.perf_counter()-t0,"cpuSeconds":cpu()});save();time.sleep(.25)
if p.poll() is None:
    event("deadlineReached");p.kill();p.wait(5)
else:
    event("exitObserved",exitCode=p.returncode)
for t in threads:t.join(2)
state["actualExitCode"]=p.returncode
state["output"]={n:b.decode("utf-8",errors="replace") for n,b in streams.items()}
state["finishedUtc"]=datetime.datetime.now(datetime.timezone.utc).isoformat()
save()
