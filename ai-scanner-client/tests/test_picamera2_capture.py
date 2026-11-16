from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from ai_scanner_client.camera.picamera2 import Picamera2Camera


@pytest.mark.parametrize("supported", [True, False])
@pytest.mark.parametrize("autofocus", [True, False])
def test_picamera_rgb_bytes_match_saved_capture_and_autofocus_is_conditional(
    tmp_path, monkeypatch, supported, autofocus
):
    instances = []
    imports = []

    class Camera:
        def __init__(self, number):
            self.camera_controls = {"AfMode": (), "AfRange": ()} if supported else {}
            self.started = False
            self.closed = False
            instances.append(self)

        def create_still_configuration(self, **configuration):
            return configuration | {"controls": {}}

        def configure(self, configuration):
            self.configuration = configuration

        def start(self):
            self.started = True

        def capture_array(self):
            rgb = np.full((3, 4, 3), (180, 40, 10), dtype=np.uint8)
            return rgb if self.configuration["main"]["format"] == "BGR888" else rgb[..., ::-1]

        def capture_file(self, destination):
            frame = self.capture_array()
            if self.configuration["main"]["format"] == "RGB888":
                frame = frame[..., ::-1]
            Image.fromarray(frame).save(destination)

        def stop(self):
            self.started = False

        def close(self):
            self.closed = True

    def import_module(name):
        imports.append(name)
        if name == "picamera2":
            return SimpleNamespace(Picamera2=Camera)
        assert name == "libcamera"
        return SimpleNamespace(
            controls=SimpleNamespace(
                AfModeEnum=SimpleNamespace(Continuous=2),
                AfRangeEnum=SimpleNamespace(Full=2),
            )
        )

    monkeypatch.setattr("ai_scanner_client.camera.picamera2.import_module", import_module)
    camera = Picamera2Camera(0, width=1280, height=720, warmup_seconds=0, autofocus=autofocus)
    camera.open()
    assert camera.read_frame()[0, 0].tolist() == [180, 40, 10]
    destination = tmp_path / "capture.png"
    camera.capture(destination)
    with Image.open(destination) as saved:
        assert saved.getpixel((0, 0)) == (180, 40, 10)
    expected = {"AfMode": 2, "AfRange": 2} if supported and autofocus else {}
    assert instances[0].configuration["controls"] == expected
    assert ("libcamera" in imports) == (supported and autofocus)
    camera.close()
    assert instances[0].closed
