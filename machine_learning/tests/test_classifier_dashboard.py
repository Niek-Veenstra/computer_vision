"""Exercise dashboard composition without trained models or external datasets."""

import unittest

from streamlit.testing.v1 import AppTest


class ClassifierDashboardTests(unittest.TestCase):
    def test_empty_installation_offers_import(self):
        app = AppTest.from_string(
            """
from unittest.mock import patch
from symbol_classifier.dashboard import main
with patch('symbol_classifier.dashboard.available_training_datasets', return_value={}):
    main()
""",
            default_timeout=45,
        ).run()
        self.assertFalse(app.exception)
        self.assertTrue(any("eerste dataset" in item.value for item in app.info))

    def test_dataset_views_work_without_a_compatible_model(self):
        app = AppTest.from_string(
            """
from contextlib import ExitStack
from pathlib import Path
import tempfile
from unittest.mock import patch
from PIL import Image
from symbol_classifier.dashboard import main

with tempfile.TemporaryDirectory() as temporary, ExitStack() as patches:
    version = Path(temporary) / '20261209-120000-000000'
    data = version / 'classifier'
    for split in ('train', 'val'):
        for index in range(2):
            folder = data / split / f'class_{index}'
            folder.mkdir(parents=True)
            Image.new('RGB', (32, 32), 'white').save(folder / 'example.png')
    (version / 'classes.txt').write_text('0\\n1\\n', encoding='utf-8')
    for module in ('dashboard', 'dashboard_dataset', 'dashboard_training'):
        patches.enter_context(patch(f'symbol_classifier.{module}.available_training_datasets',
                                    return_value={version.name: data}))
    patches.enter_context(patch('symbol_classifier.dashboard.available_trained_models', return_value={}))
    patches.enter_context(patch('symbol_classifier.dashboard_dataset.dataset_versions_to_delete', return_value=[]))
    patches.enter_context(patch('symbol_classifier.dashboard_training.model_training_statuses', return_value=[]))
    patches.enter_context(patch('symbol_classifier.dashboard.render_model_catalog'))
    patches.enter_context(patch('symbol_classifier.dashboard.render_learning_curve'))
    main()
""",
            default_timeout=45,
        ).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.tabs), 10)
        self.assertTrue(
            any("nog geen getraind model" in item.value for item in app.info)
        )
        self.assertTrue(any(button.label == "Start training" for button in app.button))


if __name__ == "__main__":
    unittest.main()
