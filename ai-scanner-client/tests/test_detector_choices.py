import asyncio
import importlib.util
import json

import pytest
from textual.widgets import Select, Static

from ai_scanner_client.config import ClientSettings
from ai_scanner_client.interfaces.textual.app import AiScannerTui
from ai_scanner_client.model_management.bundle import DetectorManifest
from ai_scanner_client.model_management.manager import ModelManager
from ai_scanner_client.model_management.registry import ModelRegistry
from ai_scanner_client.model_management.selection import ModelSelectionStore
from test_model_registry import write_bundle

if importlib.util.find_spec('PySide6'):
    from test_desktop import qt_app, desktop_services  # noqa: F401


def manager_with_choices(tmp_path):
    bundle = write_bundle(tmp_path / 'models', 'test-bundle')
    manager = ModelManager(ModelRegistry(tmp_path / 'models'), ModelSelectionStore(tmp_path/'selection.json'))
    manager.refresh()
    for run in ('original-run', 'augmented-run'):
        source = tmp_path / f'{run}.pt'
        source.write_bytes(run.encode())
        manager.configure_detector('test-bundle', source, DetectorManifest(
            format='ultralytics', architecture='yolo11n', run_id=run, model_file=source.name,
            confidence_threshold=.35, image_size=640,
        ))
    return manager, bundle


def test_explicit_switch_preserves_classifier_settings_and_persists(tmp_path):
    manager, directory = manager_with_choices(tmp_path)
    assert manager.current_selection() is None
    manager.select('test-bundle')
    options = manager.get_bundle('test-bundle').detector_options
    assert {x.run_id for x in options} == {'original-run', 'augmented-run'}
    old = next(x for x in options if x.run_id == 'original-run')
    before = json.loads((directory/'manifest.json').read_text())
    manager.select_detector('test-bundle', old.model_file)
    after = json.loads((directory/'manifest.json').read_text())
    assert {k:v for k,v in after.items() if k != 'detector'} == {k:v for k,v in before.items() if k != 'detector'}
    assert after['detector']['runId'] == 'original-run'
    assert after['detector']['confidenceThreshold'] == .35
    assert after['detector']['imageSize'] == 640
    assert manager.current_selection().model_id == 'test-bundle'
    assert (directory / old.model_file).read_bytes() == b'original-run'
    refreshed = ModelRegistry(tmp_path/'models')
    refreshed.refresh()
    assert refreshed.get('test-bundle').manifest.detector.run_id == 'original-run'
    assert len(refreshed.get('test-bundle').detector_options) == 2


def test_failed_or_unknown_choice_preserves_active_model(tmp_path):
    manager, directory = manager_with_choices(tmp_path)
    original = next(x for x in manager.get_bundle('test-bundle').detector_options if x.run_id == 'original-run')
    before = (directory/'manifest.json').read_bytes()
    with pytest.raises(ValueError):
        manager.select_detector('test-bundle', '../model.keras')
    (directory/original.model_file).write_bytes(b'corrupted')
    with pytest.raises(ValueError, match='SHA-256'):
        manager.select_detector('test-bundle', original.model_file)
    assert (directory/'manifest.json').read_bytes() == before
    manager.refresh()
    assert len(manager.get_bundle('test-bundle').detector_options) == 1
    assert manager.get_bundle('test-bundle').manifest.detector.run_id == 'augmented-run'


def test_missing_historical_weights_are_not_offered(tmp_path):
    manager, directory = manager_with_choices(tmp_path)
    old = next(x for x in manager.get_bundle('test-bundle').detector_options if x.run_id == 'original-run')
    (directory/old.model_file).unlink()
    manager.refresh()
    assert [x.run_id for x in manager.get_bundle('test-bundle').detector_options] == ['augmented-run']


def test_terminal_choice_is_explicit_and_clears_cached_models(tmp_path):
    manager, _ = manager_with_choices(tmp_path)
    manager.select('test-bundle')
    old = next(x for x in manager.get_bundle('test-bundle').detector_options if x.run_id == 'original-run')
    app = AiScannerTui(ClientSettings(models_directory=tmp_path/'models', model_selection_path=tmp_path/'selection.json'), model_manager=manager)
    async def run():
        async with app.run_test(size=(110,45)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            app.query_one('#detector-choice', Select).value = old.model_file
            assert manager.selected_bundle().manifest.detector.run_id == 'augmented-run'
            app._loaded_pipeline = object()
            app._loaded_classifier = object()
            app._loaded_model_id = 'test-bundle'
            app.use_detector()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert manager.selected_bundle().manifest.detector.run_id == 'original-run'
            assert app._loaded_pipeline is None and app._loaded_classifier is None
            assert 'original-run' in str(app.query_one('#active-detector', Static).content)
    asyncio.run(run())


@pytest.mark.skipif(importlib.util.find_spec('PySide6') is None, reason='Desktop extra missing')
def test_desktop_choice_changes_detector_and_clears_both_caches(qt_app, desktop_services, tmp_path):
    from ai_scanner_client.interfaces.pyside6.app import ScannerDesktop
    from test_desktop import wait_for
    controller, preview, *_ = desktop_services
    controller.refresh()
    source = tmp_path/'replacement.pt'
    source.write_bytes(b'replacement')
    controller.configure_detector('cnn-v1-test', source, DetectorManifest(
        format='ultralytics', architecture='yolo11n', run_id='replacement-run', model_file=source.name))
    controller.select('cnn-v1-test')
    window = ScannerDesktop(controller.settings, controller, preview)
    window.show()
    try:
        wait_for(qt_app, lambda: window._task is None and window.state is not None)
        assert window.detector_choices.count() == 2
        old = next(x for x in window.state.bundles['cnn-v1-test'].detector_options if x.run_id == 'detector-test-run')
        window.detector_choices.setCurrentIndex(window.detector_choices.findData(old.model_file))
        assert controller.manager.selected_bundle().manifest.detector.run_id == 'replacement-run'
        controller._pipeline = object()
        controller._inspection = object()
        window.choose_detector_button.click()
        wait_for(qt_app, lambda: window._task is None)
        assert controller.manager.selected_bundle().manifest.detector.run_id == 'detector-test-run'
        assert controller._pipeline is None and controller._inspection is None
        assert 'detector-test-run' in window.status.text()
    finally:
        window.close()
        wait_for(qt_app, lambda: window._can_close)
