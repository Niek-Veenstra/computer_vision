"""Classifier scores, error inspection, inference and end-to-end views."""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import streamlit as st
from PIL import Image

from symbol_classifier.dashboard_analysis import (
    confusion_figure,
    evaluate_pipeline,
    load_inference_model,
    load_rgb_image,
    pipeline_annotation,
    pipeline_error_rows,
    preprocess_dataset_image,
    project_images,
)
from symbol_classifier.dashboard_config import (
    IMAGE_EXTENSIONS,
    IMAGE_SIZE,
    PREPROCESSING_OPTIONS,
)
from symbol_classifier.dashboard_runtime import available_detector_models
from symbol_classifier.input_preprocessing import classifier_input


def render_performance(display_labels, validation_results):
    """Show per-class scores for the selected model and validation dataset."""
    rows = []
    for index, folder in enumerate(validation_results["class_names"]):
        rows.append(
            {
                "Klasse": folder,
                "Symbool": display_labels[index],
                "Voorbeelden": int(validation_results["support"][index]),
                "Precision": float(validation_results["precision"][index]),
                "Recall": float(validation_results["recall"][index]),
                "F1": float(validation_results["f1"][index]),
            }
        )
    st.dataframe(
        rows,
        hide_index=True,
        width="stretch",
        column_config={
            "Precision": st.column_config.ProgressColumn(
                format="percent", min_value=0, max_value=1
            ),
            "Recall": st.column_config.ProgressColumn(
                format="percent", min_value=0, max_value=1
            ),
            "F1": st.column_config.ProgressColumn(
                format="percent", min_value=0, max_value=1
            ),
        },
    )
    figure, axis = plt.subplots(figsize=(11, 4))
    axis.bar(display_labels, validation_results["f1"])
    axis.set(title="F1 per klasse", xlabel="Symbool", ylabel="F1", ylim=(0, 1))
    st.pyplot(figure)


def render_confusion(display_labels, training_results, validation_results):
    """Switch between training and validation without changing the model."""
    selected_split = st.radio(
        "Gegevens",
        ("Validatie", "Training"),
        horizontal=True,
        help="Training laat zien wat het model op geleerde voorbeelden doet; validatie is de relevantere controle.",
    )
    normalized = st.toggle("Normaliseer per werkelijke klasse", value=True)
    matrix_results = (
        validation_results if selected_split == "Validatie" else training_results
    )
    st.metric(
        f"Accuracy op {selected_split.lower()}", f"{matrix_results['accuracy']:.1%}"
    )
    st.pyplot(confusion_figure(matrix_results["confusion"], display_labels, normalized))


def render_errors(display_labels, validation_results):
    """Inspect incorrect predictions, filtered by actual or predicted class."""
    errors = np.flatnonzero(
        validation_results["actual"] != validation_results["predicted"]
    )
    st.write(
        f"{len(errors)} van de {len(validation_results['actual'])} "
        "validatiebeelden zijn verkeerd geclassificeerd."
    )
    filter_columns = st.columns(2)
    actual_filter = filter_columns[0].selectbox(
        "Werkelijke klasse",
        [None, *range(len(display_labels))],
        format_func=lambda index: (
            "Alle klassen" if index is None else display_labels[index]
        ),
        key="error_actual_class",
        help="Toon fouten bij beelden die werkelijk tot deze klasse behoren.",
    )
    predicted_filter = filter_columns[1].selectbox(
        "Voorspelde klasse",
        [None, *range(len(display_labels))],
        format_func=lambda index: (
            "Alle klassen" if index is None else display_labels[index]
        ),
        key="error_predicted_class",
        help="Toon fouten waarbij het model deze klasse heeft voorspeld.",
    )
    filtered_errors = errors
    if actual_filter is not None:
        filtered_errors = filtered_errors[
            validation_results["actual"][filtered_errors] == actual_filter
        ]
    if predicted_filter is not None:
        filtered_errors = filtered_errors[
            validation_results["predicted"][filtered_errors] == predicted_filter
        ]
    st.caption(f"{len(filtered_errors)} foutvoorbeelden binnen de gekozen filters.")
    if len(filtered_errors):
        selected = st.selectbox(
            "Foutvoorbeeld",
            filtered_errors.tolist(),
            format_func=lambda index: (
                f"{Path(validation_results['file_paths'][index]).name}: "
                f"{display_labels[validation_results['actual'][index]]} → "
                f"{display_labels[validation_results['predicted'][index]]}"
            ),
        )
        predicted_index = validation_results["predicted"][selected]
        st.image(validation_results["file_paths"][selected], width=240)
        st.write(
            {
                "Werkelijk": display_labels[validation_results["actual"][selected]],
                "Voorspeld": display_labels[predicted_index],
                "Zekerheid": f"{validation_results['probabilities'][selected, predicted_index]:.1%}",
            }
        )
    else:
        st.info("Geen foutvoorbeelden voor deze combinatie van klassen.")


def render_inference(
    display_labels,
    project_image_dirs,
    selected_model,
    selected_model_path,
    validation_results,
):
    """Classify an uploaded or local crop with the selected model."""
    st.write(f"Test {selected_model['label']} met een uitgesneden symbool.")
    source = st.radio(
        "Afbeeldingsbron", ("Projectbestand", "Uploaden"), horizontal=True
    )
    selected_image = None

    if source == "Projectbestand":
        directory_label = st.selectbox("Projectmap", tuple(project_image_dirs))
        directory = project_image_dirs[directory_label]
        available_images = project_images(directory)
        if available_images:
            selected_image = st.selectbox(
                "Afbeelding",
                available_images,
                format_func=lambda path: str(path.relative_to(directory)),
            )
        else:
            st.warning(f"Geen afbeeldingen gevonden in {directory}.")
    else:
        selected_image = st.file_uploader(
            "Afbeelding",
            type=tuple(extension.removeprefix(".") for extension in IMAGE_EXTENSIONS),
        )

    preprocessing = st.selectbox(
        "Beeldbewerking", PREPROCESSING_OPTIONS, key="inference_preprocessing"
    )
    if selected_image is not None:
        with Image.open(selected_image) as source_image:
            image = source_image.convert("RGB")
        image = preprocess_dataset_image(image, preprocessing)
        array = classifier_input(image, IMAGE_SIZE)[None, ...]
        model = load_inference_model(
            str(selected_model_path), selected_model_path.stat().st_mtime_ns
        )
        probabilities = model.predict(array, verbose=0)[0]
        top_indices = np.argsort(probabilities)[::-1][:5]
        st.image(image, width=280)
        st.success(
            f"Voorspelling: {display_labels[top_indices[0]]} "
            f"({probabilities[top_indices[0]]:.1%} zekerheid)"
        )
        st.dataframe(
            [
                {
                    "Klasse": validation_results["class_names"][index],
                    "Symbool": display_labels[index],
                    "Zekerheid": float(probabilities[index]),
                }
                for index in top_indices
            ],
            hide_index=True,
            width="stretch",
            column_config={
                "Zekerheid": st.column_config.ProgressColumn(
                    format="percent", min_value=0, max_value=1
                )
            },
        )


def render_pipeline(
    pipeline_data_dir, selected_model, selected_model_path, symbols, validation_results
):
    """Evaluate detection and classification together on source pages."""
    st.subheader("Detector → classifier evaluatie")
    st.write(
        "Meet eerst of YOLO ieder symbool vindt en daarna of de geselecteerde "
        "classifier de gevonden crop correct herkent. Voorspellingen worden "
        "één-op-één aan annotaties gekoppeld met intersection-over-union (IoU)."
    )
    detector_models = available_detector_models()
    pipeline_images_dir = pipeline_data_dir / "images"
    pipeline_labels_dir = pipeline_data_dir / "labels"
    pipeline_images = [
        image_path
        for image_path in project_images(pipeline_images_dir)
        if (pipeline_labels_dir / f"{image_path.stem}.txt").is_file()
    ]
    if not detector_models:
        st.warning(
            "Geen detectorcheckpoint gevonden onder runs/detect/*/weights/best.pt."
        )
    elif not pipeline_images:
        st.warning("Geen bronafbeelding met YOLO-labelbestand gevonden.")
    else:
        with st.form("pipeline_evaluation_form"):
            pipeline_controls = st.columns(5)
            detector_name = pipeline_controls[0].selectbox(
                "Detectorrun", tuple(detector_models)
            )
            pipeline_image = pipeline_controls[1].selectbox(
                "Bronpagina", pipeline_images, format_func=lambda path: path.name
            )
            confidence_threshold = pipeline_controls[2].slider(
                "Detector confidence", 0.01, 0.95, 0.25, 0.01
            )
            iou_threshold = pipeline_controls[3].slider(
                "Match-IoU", 0.10, 0.90, 0.50, 0.05
            )
            detector_image_size = pipeline_controls[4].selectbox(
                "YOLO-resolutie", (640, 960, 1280), index=1
            )
            run_pipeline = st.form_submit_button(
                "Voer end-to-end evaluatie uit", type="primary"
            )

        st.caption(
            f"Classifier: {selected_model['model_name']} / {selected_model['run_id']} · "
            f"detector: {detector_name}. Deze bronpagina's leveren ook de "
            "classifier-uitsneden; dit is geen onafhankelijke generalisatietest."
        )
        if run_pipeline:
            detector_path = detector_models[detector_name]
            label_path = pipeline_labels_dir / f"{pipeline_image.stem}.txt"
            pipeline_results = evaluate_pipeline(
                str(detector_path),
                str(selected_model_path),
                str(pipeline_image),
                str(label_path),
                tuple(validation_results["class_names"]),
                float(confidence_threshold),
                float(iou_threshold),
                int(detector_image_size),
                detector_path.stat().st_mtime_ns,
                selected_model_path.stat().st_mtime_ns,
                pipeline_image.stat().st_mtime_ns,
                label_path.stat().st_mtime_ns,
            )
            pipeline_metrics_result = pipeline_results["metrics"]
            metric_columns = st.columns(6)
            metric_columns[0].metric(
                "Detectie precision",
                f"{pipeline_metrics_result['detection_precision']:.1%}",
            )
            metric_columns[1].metric(
                "Detectie recall", f"{pipeline_metrics_result['detection_recall']:.1%}"
            )
            metric_columns[2].metric(
                "Classificatie op matches",
                f"{pipeline_metrics_result['classification_accuracy_on_matches']:.1%}",
            )
            metric_columns[3].metric(
                "End-to-end precision",
                f"{pipeline_metrics_result['end_to_end_precision']:.1%}",
            )
            metric_columns[4].metric(
                "End-to-end recall",
                f"{pipeline_metrics_result['end_to_end_recall']:.1%}",
            )
            metric_columns[5].metric(
                "End-to-end F1", f"{pipeline_metrics_result['end_to_end_f1']:.1%}"
            )

            outcome_columns = st.columns(4)
            outcome_columns[0].metric("Correct", pipeline_metrics_result["correct"])
            outcome_columns[1].metric(
                "Verkeerd geclassificeerd", pipeline_metrics_result["misclassified"]
            )
            outcome_columns[2].metric("Gemist", pipeline_metrics_result["missed"])
            outcome_columns[3].metric(
                "Extra detecties", pipeline_metrics_result["false_positives"]
            )

            annotated_image = pipeline_annotation(
                load_rgb_image(pipeline_image), pipeline_results, symbols
            )
            st.image(
                annotated_image,
                caption=(
                    "Groen: volledig correct · oranje: verkeerde klasse · "
                    "rood: gemiste annotatie · blauw: extra detectie"
                ),
                width="stretch",
            )

            actual_classes = pipeline_results["ground_truth_class_ids"]
            predicted_classes = pipeline_results["predicted_class_ids"]
            ground_truth_to_prediction = pipeline_results["ground_truth_to_prediction"]
            per_class_rows = []
            for class_id, symbol in enumerate(symbols):
                ground_truth_indices = np.flatnonzero(actual_classes == class_id)
                detected_indices = [
                    index
                    for index in ground_truth_indices
                    if ground_truth_to_prediction[index] >= 0
                ]
                correct = sum(
                    predicted_classes[ground_truth_to_prediction[index]] == class_id
                    for index in detected_indices
                )
                support = len(ground_truth_indices)
                per_class_rows.append(
                    {
                        "Symbool": symbol,
                        "Werkelijk": support,
                        "Gedetecteerd": len(detected_indices),
                        "Correct end-to-end": int(correct),
                        "Detectie recall": (
                            len(detected_indices) / support if support else 0.0
                        ),
                        "End-to-end recall": correct / support if support else 0.0,
                    }
                )
            st.subheader("Resultaat per klasse")
            st.dataframe(
                per_class_rows,
                hide_index=True,
                width="stretch",
                column_config={
                    "Detectie recall": st.column_config.ProgressColumn(
                        format="percent", min_value=0, max_value=1
                    ),
                    "End-to-end recall": st.column_config.ProgressColumn(
                        format="percent", min_value=0, max_value=1
                    ),
                },
            )
            error_rows = pipeline_error_rows(pipeline_results, symbols)
            st.subheader("Foutuitsplitsing")
            if error_rows:
                st.dataframe(
                    error_rows,
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "Detector confidence": st.column_config.NumberColumn(
                            format="percent"
                        ),
                        "IoU": st.column_config.NumberColumn(format="%.3f"),
                    },
                )
            else:
                st.success("Geen end-to-end fouten bij deze instellingen.")
