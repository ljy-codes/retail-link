"""Synthetic HTTP faults around an unchanged copied backend; never edit frozen source.

Prepare a separate payload copy, rename its server.py to native_original_server.py,
and put this file at server.py. The original backend handles the real workspace;
only /__native_fixture/* and an independent frame origin are synthetic fixtures.
"""
from __future__ import annotations
import importlib.util
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("native_original_server", ROOT / "native_original_server.py")
backend = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = backend
spec.loader.exec_module(backend)
original_get = backend.Handler.do_GET
LOG = Path(os.environ["RETAIL_NATIVE_FIXTURE_LOG"])
TRUNCATE_RELEASE = threading.Event()
def log(**values):
    with LOG.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(dict(time=time.time(), **values)) + "\n")

def get(self):
    route = self.path.split("?", 1)[0]
    if route == "/__native_fixture/release-truncated":
        TRUNCATE_RELEASE.set()
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()
        log(event="truncated-released-after-native-save")
        return
    if not route.startswith("/__native_fixture/download/"):
        return original_get(self)
    mode = route.rsplit("/", 1)[-1]
    if mode == "truncated": TRUNCATE_RELEASE.clear()
    payload = b"item,value\nnative fixture,1\n"
    total = len(payload) if mode == "success" else 8 * 1024 * 1024
    self.send_response(200)
    self.send_header("Content-Type", "text/csv")
    self.send_header("Content-Disposition", 'attachment; filename="native-' + mode + '.csv"')
    self.send_header("Content-Length", str(total))
    self.send_header("Cache-Control", "no-store")
    self.end_headers()
    log(event="download-start", mode=mode, declaredBytes=total)
    try:
        if mode == "success":
            self.wfile.write(payload)
            self.wfile.flush()
        elif mode == "truncated":
            self.wfile.write(b"x" * 65536)
            self.wfile.flush()
            # The driver releases only after the actual native save and positive staging bytes.
            # An 8-second sleep was insufficient on the observed desktop and caused a browser retry.
            released = TRUNCATE_RELEASE.wait(30)
            log(event="truncated-gate", released=released)
            self.connection.shutdown(socket.SHUT_RDWR)
            self.connection.close()
        else:
            for index in range(total // 65536):
                self.wfile.write(b"s" * 65536)
                self.wfile.flush()
                if index == 0: log(event="download-first-chunk", mode=mode)
                time.sleep(0.2)
        log(event="download-response-ended", mode=mode)
    except (BrokenPipeError, ConnectionResetError, OSError) as error:
        log(event="download-disconnected", mode=mode, error=str(error))
backend.Handler.do_GET = get

class FrameHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith('/foreign-download'):
            body = b'foreign download must be rejected\n'
            self.send_response(200)
            self.send_header('Content-Type', 'text/csv')
            self.send_header('Content-Disposition', 'attachment; filename="foreign.csv"')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            log(event='foreign-download-response', path=self.path)
            return
        body = b'''<!doctype html><meta charset="utf-8"><title>Foreign frame security fixture</title>
<script>
window.addEventListener('message', event => {
 if(event.data === 'probe') {
  const requests=[{action:'showInFolder',id:'foreign-show',path:'C:\\\\definitely-not-present.file'},
    {action:'saveFile',id:'foreign-save',filename:'foreign.csv'},
    {action:'chooseFile',id:'foreign-open'}, {action:'chooseDirectory',id:'foreign-dir'}, {action:'frontendReady'}];
  const result={origin:location.origin,bridge:typeof window.chrome?.webview?.postMessage,posted:0};
  if(result.bridge === 'function') for(const value of requests) { window.chrome.webview.postMessage(value); result.posted++; }
  parent.postMessage({nativeForeignFrame:result}, '*');
 }
});
</script><p>Foreign origin frame fixture</p>
<button id="foreign-download" onclick="for(let i=0;i<2;i++){const a=document.createElement('a');a.href='/foreign-download?i='+i;a.click();}">Download twice from foreign origin</button>'''
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *_): pass

frame_server = ThreadingHTTPServer(("127.0.0.1", 0), FrameHandler)
threading.Thread(target=frame_server.serve_forever, daemon=True).start()
log(event="foreign-frame-origin", url=f"http://127.0.0.1:{frame_server.server_port}/")
try:
    raise SystemExit(backend.main())
finally:
    frame_server.shutdown()
