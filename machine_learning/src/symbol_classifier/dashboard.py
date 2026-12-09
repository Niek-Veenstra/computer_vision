"""Streamlit entry point: select a dataset/model, then compose the dashboard tabs."""

import os
import sys
from pathlib import Path

# Streamlit starts this file directly. Prefer the package root over the local
# dataset.py module, and choose CPU inference before importing TensorFlow/Keras.
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st

from spatial_relation.dashboard import render_training as render_spatial_training
from symbol_classifier.dashboard_analysis import (
    dataset_signature,
    evaluate_model,
    model_output_class_count,
    symbol_for,
)
from symbol_classifier.dashboard_analysis import resize_comparison as resize_comparison
from symbol_classifier.dashboard_dataset import (
    render_dataset_browser,
    render_mutations,
    render_resize_comparison,
)
from symbol_classifier.dashboard_results import (
    render_confusion,
    render_errors,
    render_inference,
    render_performance,
    render_pipeline,
)
from symbol_classifier.dashboard_runtime import (
    available_trained_models as available_trained_models,
)
from symbol_classifier.dashboard_training import (
    render_learning_curve,
    render_model_training,
)
from symbol_classifier.dataset_import_dashboard import render_dataset_import
from symbol_classifier.dataset_versions import (
    available_training_datasets,
    dataset_version_label,
    recorded_dataset_label,
)
from symbol_classifier.model_catalog_dashboard import render_model_catalog
from yolo.dashboard import render_yolo


def main() -> None:
    """Resolve shared selections once and pass them to the individual tab views."""
    st.set_page_config(page_title="Classifierprestaties", page_icon="📊", layout="wide")
    st.title("Modeldashboard")
    section = st.radio(
        "Onderdeel",
        ("Symboolherkenning", "YOLO", "Spatial relations trainen"),
        horizontal=True,
        key="dashboard_section",
    )
    if section == "YOLO":
        render_yolo()
        return
    if section == "Spatial relations trainen":
        render_spatial_training()
        return
    # Apply import callbacks before constructing widgets with these state keys.
    pending_dataset = st.session_state.pop("pending_imported_dataset", None)
    if pending_dataset:
        for key in (
            "evaluation_dataset",
            "browsing_dataset_version",
            "training_dataset_version",
        ):
            st.session_state[key] = pending_dataset
    imported_message = st.session_state.pop("dataset_imported_message", None)
    if imported_message:
        st.success(imported_message)
    dataset_message = st.session_state.pop("dataset_deleted_message", None)
    if dataset_message:
        st.success(dataset_message)
    renamed_message = st.session_state.pop("dataset_renamed_message", None)
    if renamed_message:
        st.success(renamed_message)
    datasets = available_training_datasets()
    if not datasets:
        st.info("Voeg je eerste dataset toe.")
        render_dataset_import()
        st.stop()
    if st.session_state.get("evaluation_dataset") not in (None, *datasets):
        st.session_state.pop("evaluation_dataset")
    evaluation_dataset_version = st.selectbox(
        "Dataset voor evaluatie",
        tuple(datasets),
        format_func=dataset_version_label,
        key="evaluation_dataset",
    )
    data_dir = datasets[evaluation_dataset_version]
    class_file = data_dir.parent / "classes.txt"
    pipeline_data_dir = data_dir.parent
    project_image_dirs = {
        "Uitgesneden symbolen": Path("ml_data/clipped_images"),
        "Validatieset": data_dir / "val",
        "Trainingsset": data_dir / "train",
        "Bronafbeeldingen": pipeline_data_dir / "images",
    }
    st.caption(f"Evaluatie op {data_dir / 'val'}")

    # Evaluation and inference share one model selection. A different class count
    # cannot be compared against this dataset's labels.
    all_trained_models = available_trained_models()
    symbols = class_file.read_text(encoding="utf-8").splitlines()
    dataset_class_count = len(symbols)
    trained_models = {}
    for key, model_record in all_trained_models.items():
        metadata_classes = model_record.get("metadata", {}).get("class_names")
        output_count = (
            len(metadata_classes)
            if metadata_classes
            else model_output_class_count(
                str(model_record["path"]), model_record["path"].stat().st_mtime_ns
            )
        )
        if output_count == dataset_class_count:
            trained_models[key] = model_record
    if st.session_state.get("evaluation_model") not in (None, *trained_models):
        st.session_state.pop("evaluation_model")
    deleted_message = st.session_state.pop("model_deleted_message", None)
    if deleted_message:
        st.success(deleted_message)
    stopped_message = st.session_state.pop("training_stopped_message", None)
    if stopped_message:
        st.warning(stopped_message)
    class_names = sorted(
        path.name for path in (data_dir / "val").iterdir() if path.is_dir()
    )
    display_labels = [symbol_for(folder, symbols) for folder in class_names]
    # Dataset inspection and training also work before the first compatible model.
    selected_model = selected_model_path = None
    validation_results = training_results = None
    if trained_models:
        selected_model_key = st.selectbox(
            "Model voor resultaten en inference",
            tuple(trained_models),
            format_func=lambda key: trained_models[key]["label"],
            key="evaluation_model",
        )
        selected_model = trained_models[selected_model_key]
        selected_model_path = selected_model["path"]
        st.caption(
            f"Geselecteerd: {selected_model['label']} — bestand: {selected_model_path}"
        )
        selected_metadata = selected_model.get("metadata", {})
        if selected_metadata:
            st.caption(
                f"Getraind op: {recorded_dataset_label(selected_metadata.get('dataset_version', 'niet vastgelegd'))} · "
                f"Evaluatie op: {dataset_version_label(evaluation_dataset_version)}."
            )
            st.caption(
                f"Seed {selected_metadata.get('seed', '?')} · "
                f"maximaal {selected_metadata.get('epochs', '?')} epochs · "
                f"learning rate {selected_metadata.get('learning_rate', '?')} · "
                f"{selected_metadata.get('parameters', '?')} parameters"
            )

        validation_results = evaluate_model(
            str(selected_model_path),
            str(data_dir),
            "val",
            selected_model_path.stat().st_mtime_ns,
            dataset_signature(data_dir / "val"),
        )
        training_results = evaluate_model(
            str(selected_model_path),
            str(data_dir),
            "train",
            selected_model_path.stat().st_mtime_ns,
            dataset_signature(data_dir / "train"),
        )
        display_labels = [
            symbol_for(folder, symbols) for folder in validation_results["class_names"]
        ]

        columns = st.columns(5)
        columns[0].metric("Accuracy", f"{validation_results['accuracy']:.1%}")
        columns[1].metric(
            "Balanced accuracy", f"{validation_results['balanced_accuracy']:.1%}"
        )
        columns[2].metric("Macro-F1", f"{validation_results['macro_f1']:.1%}")
        columns[3].metric(
            "Macro-precision", f"{validation_results['macro_precision']:.1%}"
        )
        columns[4].metric("Loss", f"{validation_results['loss']:.3f}")

    elif all_trained_models:
        st.info(
            f"Deze dataset heeft {dataset_class_count} klassen, maar er zijn nog geen modellen "
            "met dit aantal uitvoerklassen. De dataset is klaar voor import en training."
        )
    else:
        st.info(
            "Er is nog geen getraind model. Start je eerste training in de tab Model trainen."
        )

    (
        dataset_inspection_tab,
        performance_tab,
        confusion_tab,
        errors_tab,
        inference_tab,
        pipeline_tab,
        dataset_mutation_tab,
        model_training_tab,
        model_catalog_tab,
        learning_curve_tab,
    ) = st.tabs(
        [
            "Dataset",
            "Per klasse",
            "Confusion matrix",
            "Fouten",
            "Inference",
            "End-to-end",
            "Dataset mutatie",
            "Model trainen",
            "Modellen en modelmutaties",
            "Training runs",
        ]
    )

    if trained_models:
        with performance_tab:
            render_performance(
                display_labels=display_labels, validation_results=validation_results
            )

        with confusion_tab:
            render_confusion(
                display_labels=display_labels,
                training_results=training_results,
                validation_results=validation_results,
            )

        with errors_tab:
            render_errors(
                display_labels=display_labels, validation_results=validation_results
            )

        with inference_tab:
            render_inference(
                display_labels=display_labels,
                project_image_dirs=project_image_dirs,
                selected_model=selected_model,
                selected_model_path=selected_model_path,
                validation_results=validation_results,
            )

        with pipeline_tab:
            render_pipeline(
                pipeline_data_dir=pipeline_data_dir,
                selected_model=selected_model,
                selected_model_path=selected_model_path,
                symbols=symbols,
                validation_results=validation_results,
            )

    else:
        for tab in (
            performance_tab,
            confusion_tab,
            errors_tab,
            inference_tab,
            pipeline_tab,
        ):
            with tab:
                st.info(
                    "Train eerst een model via Model trainen om deze resultaten te bekijken."
                )

    with dataset_inspection_tab:
        render_dataset_browser()

    with dataset_mutation_tab:
        render_mutations()

    with dataset_inspection_tab:
        # Resize diagnostics intentionally follow the evaluation selection; browsing
        # another dataset above must not relabel the selected model's predictions.
        render_resize_comparison(
            class_names=class_names,
            data_dir=data_dir,
            display_labels=display_labels,
            selected_model=selected_model,
            selected_model_path=selected_model_path,
            symbols=symbols,
            trained_models=trained_models,
            training_results=training_results,
            validation_results=validation_results,
        )

    with model_training_tab:
        if not render_model_training(trained_models=trained_models):
            return

    with model_catalog_tab:
        render_model_catalog()

    with learning_curve_tab:
        render_learning_curve()

    st.caption(
        "De train- en validatie-uitsneden komen uit dezelfde twee bronafbeeldingen. "
        "Deze cijfers zijn daardoor een interne controle en geen onafhankelijke test op nieuwe beelden."
    )


if __name__ == "__main__":
    main()
