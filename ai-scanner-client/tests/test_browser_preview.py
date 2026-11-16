import io

import httpx
from PIL import Image

from ai_scanner_client.camera.browser_preview import BrowserPreviewWindow


def test_browser_preview_serves_camera_and_controls_without_desktop(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(
        "ai_scanner_client.camera.browser_preview.subprocess.Popen",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Must not open a terminal")),
    )
    opened = []
    window = BrowserPreviewWindow(port=0, on_open=opened.append)
    try:
        window.open()
        assert opened == [window.url]
        window.show(Image.new("RGB", (128, 64), "red"))
        with httpx.Client(trust_env=False) as client:
            html = client.get(window.url)
            assert html.status_code == 200
            assert "<img" in html.text
            assert "Opslaan" in html.text
            assert html.headers["cache-control"] == "no-store"
            response = client.get(window.url + "frame.jpg")
            assert response.headers["content-type"] == "image/jpeg"
            with Image.open(io.BytesIO(response.content)) as frame:
                assert frame.size == (128, 64)
                assert frame.getpixel((0, 0))[0] > 240
            assert window.poll_key() == -1
            for action, key in [("review", 32), ("save", 13), ("retry", 114), ("cancel", 27)]:
                assert client.post(window.url + "action", content=action).status_code == 200
                assert window.poll_key() == key
            assert client.post(window.url + "action", content="delete").status_code == 400
            assert window.poll_key() == -1
            root = str(httpx.URL(window.url).copy_with(path="/"))
            assert client.get(root).status_code == 404
            assert client.post(root + "action", content="save").status_code == 404
        assert window._server.server_address[0] == "127.0.0.1"
    finally:
        window.close()
    assert window._thread is None
    assert window._server is None
