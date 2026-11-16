import json
from pathlib import Path

import pytest
from PIL import Image

from ai_scanner_client.inference.detector import DetectionCandidate
from ai_scanner_client.inference.evaluation import (
    DatasetDetectionEvaluator,
    EvaluationBox,
    match_boxes,
)
from ai_scanner_client.model_management.registry import ModelRegistry


def test_box_matching_counts_duplicates_misses_and_wrong_classes():
    truth = [EvaluationBox(0, 0, 0, 10, 10), EvaluationBox(0, 20, 0, 30, 10)]
    predictions = [
        DetectionCandidate(0, 0, 10, 10, 0.9),
        DetectionCandidate(0, 0, 10, 10, 0.8),
        DetectionCandidate(20, 0, 30, 10, 0.7, class_index=1),
    ]
    matched, fp, fn = match_boxes(truth, predictions, 0.5)
    assert matched == [(0, 0, 1.0)]
    assert fp == [1, 2]
    assert fn == [1]


def test_local_dataset_evaluation_uses_all_splits_and_reports_missing_test(tmp_path: Path):
    from test_tui import write_bundle

    models = tmp_path / "models"
    write_bundle(models)
    registry = ModelRegistry(models)
    registry.refresh()
    dataset = tmp_path / "dataset"
    for split in ["train", "val"]:
        (dataset / "images" / split).mkdir(parents=True)
        (dataset / "labels" / split).mkdir(parents=True)
        Image.new("RGB", (100, 80), "white").save(dataset / "images" / split / "image.png")
        (dataset / "labels" / split / "image.txt").write_text("0 0.5 0.5 0.2 0.25\n")
    calls = []

    class Detector:
        def detect(self, image, *, confidence_threshold, image_size):
            calls.append((image.size, confidence_threshold, image_size))
            return [DetectionCandidate(40, 30, 60, 50, 0.9), DetectionCandidate(0, 0, 5, 5, 0.2)]

    evaluator = DatasetDetectionEvaluator(registry.get("cnn-v1-test"), Detector())
    summary = evaluator.run(dataset, tmp_path / "output", image_sizes=[640, 960])
    assert len(calls) == 4
    assert all(size == (100, 80) and conf == 0.1 for size, conf, _ in calls)
    assert summary["missing_splits"] == ["test"]
    for row in summary["metrics"]:
        assert row["tp"] == 1
        assert row["fn"] == 0
        assert row["fp"] == (1 if row["confidence"] == 0.1 else 0)
    assert len(json.loads((tmp_path / "output" / "predictions.json").read_text())) == 4
    assert (tmp_path / "output" / "train-640-examples.jpg").is_file()
    assert (tmp_path / "output" / "val-960-examples.jpg").is_file()
    with pytest.raises(FileExistsError):
        evaluator.run(dataset, tmp_path / "output", image_sizes=[640])


def test_full_page_probe_collapses_operator_classes_only_when_explicit(tmp_path):
    from test_tui import write_bundle

    write_bundle(tmp_path / "models")
    registry = ModelRegistry(tmp_path / "models")
    registry.refresh()
    dataset = tmp_path / "pages"
    (dataset / "images").mkdir(parents=True)
    (dataset / "labels").mkdir()
    Image.new("RGB", (100, 80), "white").save(dataset / "images" / "page.png")
    (dataset / "labels" / "page.txt").write_text("7 0.5 0.5 0.2 0.25\n")

    class Detector:
        def detect(self, image, **kwargs):
            return [DetectionCandidate(40, 30, 60, 50, 0.9, class_index=0)]

    evaluator = DatasetDetectionEvaluator(registry.get("cnn-v1-test"), Detector())
    result = evaluator.run(dataset, tmp_path / "report", image_sizes=[640], full_pages=True)
    assert result["classes_collapsed_to_symbol"]
    assert result["splits"]["full_pages"]["objects"] == 1
    assert all(row["tp"] == 1 and row["fn"] == 0 for row in result["metrics"])
    assert (dataset / "labels" / "page.txt").read_text() == "7 0.5 0.5 0.2 0.25\n"
