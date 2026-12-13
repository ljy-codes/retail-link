"""Read one owned macOS process's real argv via KERN_PROCARGS2.

Parse exactly argc argument strings. Never serialize the trailing environment.
"""
import ctypes
import json
import struct
import sys

if sys.platform != "darwin" or len(sys.argv) != 2:
    raise SystemExit("Usage on macOS: read_macos_process_argv.py <pid>")
pid = int(sys.argv[1])
if pid <= 0:
    raise SystemExit("Invalid PID")
libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
mib = (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2, process PID.
size = ctypes.c_size_t(1024*1024)
buffer = ctypes.create_string_buffer(size.value)
if libc.sysctl(mib, 3, buffer, ctypes.byref(size), None, 0) != 0:
    raise OSError(ctypes.get_errno(), "KERN_PROCARGS2 failed")
data = buffer.raw[:size.value]
argc = struct.unpack_from("i", data)[0]
if not 1 <= argc <= 4096:
    raise ValueError("Unexpected argument count")
offset = 4
end = data.index(b"\0", offset)
executable = data[offset:end].decode("utf-8")
offset = end
while offset < len(data) and data[offset] == 0:
    offset += 1
arguments = []
for _ in range(argc):
    end = data.index(b"\0", offset)
    arguments.append(data[offset:end].decode("utf-8"))
    offset = end+1
print(json.dumps({"pid": pid, "argc": argc, "kernelExecutable": executable,
                  "arguments": arguments, "environmentSerialized": False}, ensure_ascii=False))
