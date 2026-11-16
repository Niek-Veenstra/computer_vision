import io
import os
import secrets
import shutil
import subprocess
from collections.abc import Callable
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Empty, SimpleQueue
from threading import Lock, Thread
from urllib.parse import urlsplit

from PIL import Image

from ai_scanner_client.camera.base import CameraError

_PREVIEW_HTML = """<!doctype html>
<html lang="nl"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>AI Scanner · Camera preview</title>
<style>
:root{color-scheme:dark;font:16px system-ui;background:#101923;color:#edf5fa}
body{max-width:1280px;margin:24px auto;padding:0 20px}
header{display:flex;align-items:center;gap:12px}h1{font-size:24px}
.dot{width:10px;height:10px;border-radius:50%;background:#00edaa}
img{display:block;width:100%;max-height:72vh;object-fit:contain;background:#071017;
 border:1px solid #314456;border-radius:12px}
nav{display:flex;gap:12px;flex-wrap:wrap;margin:20px 0}
button{font:inherit;padding:12px 20px;border:1px solid #567084;border-radius:8px;
 background:#203345;color:white;cursor:pointer}button:hover{background:#34516a}
button.primary{background:#00c893;color:#071e19;border-color:#00c893}
small,p{color:#adbfcd}#status{min-height:24px}
</style>
<header><span class="dot"></span><h1>AI Scanner · Marker preview</h1></header>
<p>Richt de camera. De boxes tonen de herkende symbolen en hun confidence.</p>
<img id="camera" alt="Camerabeeld laden…">
<nav><button data-action="review">Spatie · Controleer</button>
<button class="primary" data-action="save">Enter · Opslaan</button>
<button data-action="retry">R · Opnieuw</button>
<button data-action="cancel">Esc · Annuleren</button></nav>
<p id="status">Opslaan werkt na het stilzetten met Spatie. Esc annuleert zonder wijziging.</p>
<small>Het grote beeld toont de laatste herkenning;
de kleine LIVE-weergave helpt bij richten.</small>
<script>
const base=location.pathname, image=document.querySelector('#camera');let stopped=false;
async function refresh(){
 try{const response=await fetch(base+'frame.jpg',{cache:'no-store'});
 if(!response.ok)throw Error();const blob=await response.blob(),url=URL.createObjectURL(blob);
 const previous=image.src;image.src=url;
 if(previous.startsWith('blob:'))URL.revokeObjectURL(previous);
 }catch{stopped=true;document.querySelector('#status').textContent=
 'Preview gesloten. Bekijk de scannerclient voor het resultaat of open een nieuwe preview.';}
 if(!stopped)setTimeout(refresh,80);
}
async function act(action){if(stopped)return;
 try{await fetch(base+'action',{method:'POST',body:action});}
 catch{stopped=true;}}
document.querySelectorAll('button').forEach(b=>b.onclick=()=>act(b.dataset.action));
window.addEventListener('keydown',e=>{
 const action={Space:'review',Enter:'save',KeyR:'retry',Escape:'cancel'}[e.code];
 if(action){e.preventDefault();act(action);}});
window.addEventListener('pagehide',()=>navigator.sendBeacon(base+'action','cancel'));
refresh();
</script></html>"""


class BrowserPreviewWindow:
    """Loopback-only camera preview; HTTP threads never access cameras or models."""

    def __init__(self, *, on_open: Callable[[str], None] | None = None, port: int = 8765):
        self._on_open = on_open
        self._port = port
        self._token = secrets.token_urlsafe(24)
        self._frames_lock = Lock()
        self._jpeg = b""
        self._actions: SimpleQueue[int] = SimpleQueue()
        self._server: ThreadingHTTPServer | None = None
        self._thread: Thread | None = None
        self.url = ""

    def open(self) -> None:
        owner = self
        prefix = f"/{self._token}/"

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def respond(self, status: int, content_type: str, body: bytes) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                with suppress(BrokenPipeError, ConnectionResetError):
                    self.wfile.write(body)

            def do_GET(self) -> None:
                path = urlsplit(self.path).path
                if path == prefix:
                    self.respond(200, "text/html; charset=utf-8", _PREVIEW_HTML.encode())
                elif path == prefix + "frame.jpg":
                    with owner._frames_lock:
                        jpeg = owner._jpeg
                    self.respond(200, "image/jpeg", jpeg)
                else:
                    self.respond(404, "text/plain", b"Not found")

            def do_POST(self) -> None:
                if urlsplit(self.path).path != prefix + "action":
                    self.respond(404, "text/plain", b"Not found")
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = 0
                if not 0 < length <= 16:
                    self.respond(400, "text/plain", b"Invalid action")
                    return
                action = self.rfile.read(length).decode("ascii", errors="replace")
                keys = {"review": 32, "save": 13, "retry": ord("r"), "cancel": 27}
                if action not in keys:
                    self.respond(400, "text/plain", b"Invalid action")
                    return
                owner._actions.put(keys[action])
                self.respond(200, "text/plain", b"OK")

        self.show(Image.new("RGB", (640, 360), "#10202b"))
        try:
            self._server = ThreadingHTTPServer(("127.0.0.1", self._port), Handler)
        except OSError as error:
            raise CameraError(
                f"Previewpoort {self._port} is niet beschikbaar. "
                "Sluit een andere preview of stel PI_CLIENT_PREVIEW_PORT in."
            ) from error
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}{prefix}"
        self._thread = Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        if self._on_open is not None:
            self._on_open(self.url)
        # Never invoke a terminal browser from within the Textual application.
        if (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) and shutil.which(
            "xdg-open"
        ):
            environment = os.environ.copy()
            environment.pop("BROWSER", None)
            with suppress(OSError):
                subprocess.Popen(
                    ["xdg-open", self.url],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=environment,
                )

    def show(self, image: Image.Image) -> None:
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=85)
        with self._frames_lock:
            self._jpeg = buffer.getvalue()

    def poll_key(self) -> int:
        try:
            return self._actions.get_nowait()
        except Empty:
            return -1

    def close(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
