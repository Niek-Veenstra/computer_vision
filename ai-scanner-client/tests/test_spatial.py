import json
from pathlib import Path

import numpy as np
import pytest

from ai_scanner_client.inference.expression import ExpressionAssembler
from ai_scanner_client.inference.spatial import SpatialRelationClassifier, RELATIONS
from ai_scanner_client.inference.spatial_features import FEATURE_NAMES, extract_features
from ai_scanner_client.models import BoundingBox, DetectedSymbol, Prediction, SpatialRelation


def symbol(label, box):
    return DetectedSymbol(box=BoundingBox(left=box[0], top=box[1], right=box[2], bottom=box[3]),
                          detection_confidence=.9, prediction=Prediction(model_id='test',
                          architecture='cnn_v1', run_id='test', label=label,
                          confidence=.9, class_index=0))


def schema(path):
    path.write_text(json.dumps(dict(model='spatial_relation_mlp_v1', feature_schema_version=1,
                                   features=list(FEATURE_NAMES), classes=list(RELATIONS))))
    return path


class Relations:
    def __init__(self, edges):
        self.edges = edges

    def predict_pairs(self, boxes, pairs):
        return [SpatialRelation(source_index=a, target_index=b,
                                label=self.edges.get((a,b), 'NONE'), confidence=.98,
                                probabilities=[.98 if name == self.edges.get((a,b), 'NONE')
                                               else .01 for name in RELATIONS]) for a,b in pairs]


def test_exponent_combines_cnn_labels_with_geometry_without_skipping_symbols():
    detections = [symbol('2', [0,20,20,60]), symbol('3', [22,0,34,24]),
                  symbol('+', [45,25,65,55]), symbol('5', [75,20,95,60])]
    assembler = ExpressionAssembler(Relations({(0,1):'SUPERSCRIPT', (0,2):'RIGHT', (2,3):'RIGHT'}))
    sequence, relations, warnings = assembler.assemble(detections)
    assert sequence == '2^{3}+5'
    assert not warnings
    assert sum(r.accepted for r in relations) == 3
    assert (0,3) not in assembler.candidate_pairs(detections)


def test_none_preserves_unconnected_symbols_and_warns():
    assembler = ExpressionAssembler(Relations({}))
    assert assembler.assemble([]) == ('', [], [])
    result, relations, warnings = assembler.assemble([symbol('2',[0,0,10,20]), symbol('5',[20,0,30,20])])
    assert result == r'2\quad 5'
    assert warnings and not any(r.accepted for r in relations)


def test_features_are_resolution_independent():
    a, b = np.array([[10,20,30,60]]), np.array([[35,5,45,25]])
    np.testing.assert_allclose(extract_features(a,b), extract_features(a*7,b*7))
    assert extract_features(a,b).shape == (1,8)


def test_batched_predictions_use_same_features_and_class_order(tmp_path):
    class Model:
        input_shape, output_shape = (None,8), (None,3)
        calls = []
        def __call__(self, features, training):
            assert training is False
            self.calls.append(features)
            return np.tile([.05,.9,.05], (len(features),1))
    model = Model()
    predictor = SpatialRelationClassifier(Path('unused'), schema(tmp_path/'schema.json'), loader=lambda _:model)
    boxes = np.array([[0,20,20,60], [22,0,34,24], [45,25,65,55]])
    results = predictor.predict_pairs(boxes, [(0,1),(0,2)], batch_size=1)
    assert [r.label for r in results] == ['SUPERSCRIPT','SUPERSCRIPT']
    np.testing.assert_allclose(model.calls[0], extract_features(boxes[[0]],boxes[[1]]))
    assert len(model.calls) == 2
    assert predictor.predict_pairs([],[]) == []


def test_incompatible_schema_is_rejected_before_loading(tmp_path):
    path = schema(tmp_path/'schema.json')
    value = json.loads(path.read_text())
    value['classes'].reverse()
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match='schema'):
        SpatialRelationClassifier(Path('unused'), path, loader=lambda _:pytest.fail('must not load'))


def test_camera_preserves_exponent_sequence():
    from test_page_recognizer import FakeCamera, FakePipeline
    from ai_scanner_client.scanning.page import CameraPageRecognizer
    class Pipeline(FakePipeline):
        def predict(self, *args, **kwargs):
            return super().predict(*args, **kwargs).model_copy(update={'sequence':'1^{2}'})
    result = CameraPageRecognizer(Pipeline(), FakeCamera()).predict(confidence_threshold=.45)
    assert result.sequence == '1^{2}'


def test_pipeline_runs_assembler_after_sorting_and_preserves_metadata():
    from PIL import Image
    from test_pipeline import FakeClassifier, FakeDetector
    from ai_scanner_client.inference.pipeline import SymbolRecognitionPipeline
    assembler = ExpressionAssembler(Relations({(0,1):'RIGHT'}))
    pipeline = SymbolRecognitionPipeline(FakeDetector(), FakeClassifier("RGB"), model_id='test',
        classifier_architecture='cnn_v1', classifier_run_id='cnn-run',
        detector_architecture='yolo11n', detector_run_id='yolo-run',
        expression_assembler=assembler, spatial_architecture='spatial_relation_mlp_v1',
        spatial_run_id='mlp-run')
    result = pipeline.predict_image(Image.new('RGB',(100,80)), confidence_threshold=.4)
    assert result.sequence == '08'
    assert result.spatial_run_id == 'mlp-run'
    assert result.relations[0].accepted
    assert result.detections[result.relations[0].source_index].prediction.label == '0'


def test_attach_model_preserves_selection_and_rejects_tampering(tmp_path, monkeypatch):
    from test_model_registry import write_bundle
    from ai_scanner_client.model_management.registry import ModelRegistry
    from ai_scanner_client.model_management.manager import ModelManager
    from ai_scanner_client.model_management.selection import ModelSelectionStore
    directory = tmp_path/'models'
    write_bundle(directory, 'test')
    manager = ModelManager(ModelRegistry(directory), ModelSelectionStore(tmp_path/'selected.json'))
    manager.refresh()
    manager.select('test')
    weights = tmp_path/'new.keras'
    weights.write_bytes(b'validated-model')
    monkeypatch.setattr('ai_scanner_client.inference.spatial.SpatialRelationClassifier', lambda *args:None)
    result = manager.configure_spatial('test', weights, schema(tmp_path/'schema.json'), run_id='mlp-run')
    assert result.models[0].has_spatial
    bundle = manager.selected_bundle()
    assert bundle.manifest.id == 'test'
    assert bundle.model_path.read_bytes() == b'model'
    assert bundle.manifest.spatial.run_id == 'mlp-run'
    bundle.spatial_model_path.write_bytes(b'corrupted')
    assert manager.refresh().invalid_bundles
