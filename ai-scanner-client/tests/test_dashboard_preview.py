import asyncio

from PIL import Image
from textual.widgets import Button, Static

from ai_scanner_client.config import ClientSettings
from ai_scanner_client.interfaces.textual.app import AiScannerTui
from ai_scanner_client.interfaces.textual.camera_preview import (
    CameraPreviewScreen,
    DashboardPreview,
)


def test_dashboard_pixels_preserve_colors_and_resize():
    preview = DashboardPreview()
    preview.set_size(2, 1)
    image = Image.new("RGB", (2, 2), "red")
    image.putpixel((0, 1), (0, 255, 0))
    preview.show(image)
    snapshot = preview.snapshot()
    assert snapshot.image.plain == "▀▀"
    style = snapshot.image.spans[0].style
    assert style.color.triplet == (255, 0, 0)
    assert style.bgcolor.triplet == (0, 255, 0)
    preview.close()
    assert preview.poll_key() == 27
    preview.prepare()
    assert preview.poll_key() == -1
    assert preview.snapshot() is None


def test_dashboard_screen_controls_review_save_retry_cancel(tmp_path):
    from test_recognition_preview import page_result

    preview = DashboardPreview()
    result = page_result().model_copy(update={"sequence": "8"})
    app = AiScannerTui(
        ClientSettings(
            models_directory=tmp_path / "models", model_selection_path=tmp_path / "state"
        )
    )

    async def run():
        async with app.run_test(size=(100, 40)) as pilot:
            await app.workers.wait_for_complete()
            screen = CameraPreviewScreen(preview)
            await app.push_screen(screen)
            await pilot.pause()
            await pilot.press("enter")
            assert preview.poll_key() == -1  # No commit during live aiming.
            preview.set_state(result, False)
            preview.show(Image.new("RGB", (640, 480), "red"))
            screen._refresh_frame()
            assert "8 (95%)" in str(screen.query_one("#camera-labels", Static).content)
            identity = str(screen.query_one("#camera-detector", Static).content)
            assert result.detector_architecture in identity
            assert result.detector_run_id in identity
            # Identity must remain visible even when the detector finds no objects.
            preview.set_state(result.model_copy(update={"detections": []}), False)
            preview.show(Image.new("RGB", (640, 480), "red"))
            screen._refresh_frame()
            assert str(screen.query_one("#camera-detector", Static).content) == identity
            assert screen.query_one("#camera-save", Button).disabled
            await pilot.press("space")
            assert preview.poll_key() == 32
            preview.set_state(result, True)
            preview.show(Image.new("RGB", (640, 480), "red"))
            screen._refresh_frame()
            assert not screen.query_one("#camera-save", Button).disabled
            await pilot.press("r")
            assert preview.poll_key() == ord("r")
            await pilot.press("enter")
            assert preview.poll_key() == 13
            app.pop_screen()
            await pilot.pause()
            preview.prepare()
            cancel_screen = CameraPreviewScreen(preview)
            await app.push_screen(cancel_screen)
            await pilot.pause()
            await pilot.press("escape")
            assert preview.poll_key() == 27
            app.pop_screen()

    asyncio.run(run())


def test_marker_preview_stays_in_dashboard_and_can_reopen_after_cancel(tmp_path, monkeypatch):
    from test_recognition_preview import PreviewCamera, PreviewPipeline
    from test_recording_session import MARKER_ID, FakeBackend, FakeCamera, FakeClassifier

    from ai_scanner_client.camera.recognition_preview import RecognitionCameraPreview
    from ai_scanner_client.scanning.session import RecordingSession

    def forbidden_browser(*args, **kwargs):
        raise AssertionError("The dashboard must not open a browser or HTTP server")

    monkeypatch.setattr(
        "ai_scanner_client.camera.recognition_preview.BrowserPreviewWindow", forbidden_browser
    )

    class Camera(FakeCamera, PreviewCamera):
        pass

    bridge = DashboardPreview()
    backend = FakeBackend()
    recording = RecordingSession(
        FakeClassifier(),
        backend,
        Camera(),
        RecognitionCameraPreview(
            None, PreviewPipeline(), display=bridge, on_state=bridge.set_state
        ),
    )
    session, document = recording.start()
    app = AiScannerTui(
        ClientSettings(
            models_directory=tmp_path / "models", model_selection_path=tmp_path / "state"
        )
    )
    app._recording = recording
    app._dashboard_preview = bridge

    async def wait_for(pilot, predicate):
        for _ in range(40):
            if predicate():
                return
            await pilot.pause(0.05)
        raise AssertionError("Preview did not reach the expected state")

    async def run():
        async with app.run_test(size=(100, 40)) as pilot:
            await app.workers.wait_for_complete()
            app._display_recording(session, document, "Test camera")
            app._selected_marker_id = MARKER_ID
            app.action_scan_marker()
            await wait_for(
                pilot,
                lambda: isinstance(app.screen, CameraPreviewScreen) and app.screen._has_result,
            )
            assert backend.update_version is None
            await pilot.press("space")
            await wait_for(pilot, lambda: app.screen._frozen)
            await pilot.press("escape")
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert not isinstance(app.screen, CameraPreviewScreen)
            assert backend.update_version is None
            assert app._marker_preview_active is False

            app.action_scan_marker()
            await wait_for(
                pilot,
                lambda: isinstance(app.screen, CameraPreviewScreen) and app.screen._has_result,
            )
            await pilot.press("space")
            await wait_for(pilot, lambda: app.screen._frozen)
            await pilot.press("enter")
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert not isinstance(app.screen, CameraPreviewScreen)
            assert backend.update_version == 3
            assert document.markers[0].content[0].value == "8"
            assert document.version == 4

    asyncio.run(run())


def test_dashboard_limits_frame_rate_and_does_not_redraw_frozen_image(monkeypatch):
    now = [1.0]
    monkeypatch.setattr(
        "ai_scanner_client.interfaces.textual.camera_preview.monotonic", lambda: now[0]
    )
    preview = DashboardPreview()
    image = Image.new("RGB", (1280, 720), "red")
    preview.set_size(300, 100)
    preview.show(image)
    first = preview.snapshot()
    assert len(first.image.plain.splitlines()) <= 24
    assert len(first.image.plain.splitlines()[0]) <= 80
    preview.show(image)
    assert preview.snapshot().revision == first.revision
    now[0] += 0.3
    preview.show(image)
    assert preview.snapshot().revision > first.revision

    # Review changes bypass the throttle so the save button becomes available promptly.
    preview.set_state(None, True)
    preview.show(image)
    frozen_revision = preview.snapshot().revision
    now[0] += 10
    preview.show(image)
    assert preview.snapshot().revision == frozen_revision
    preview.set_size(40, 10)
    preview.show(image)
    assert preview.snapshot().revision > frozen_revision


def test_dashboard_combines_adjacent_cells_with_the_same_color():
    preview = DashboardPreview()
    preview.show(Image.new("RGB", (80, 40), "red"))
    snapshot = preview.snapshot()
    assert len(snapshot.image.spans) == 20  # One style run per row, not 1,600 spans.
