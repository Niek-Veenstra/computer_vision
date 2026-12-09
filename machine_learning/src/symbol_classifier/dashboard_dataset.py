"""Dataset browsing, versioned mutations and diagnostic resize views."""

from pathlib import Path

import numpy as np
import streamlit as st
from PIL import Image, ImageOps

from symbol_classifier.dashboard_analysis import (
    class_counts,
    dataset_balance_figure,
    load_inference_model,
    load_rgb_image,
    preprocess_dataset_image,
    project_images,
    resize_comparison,
    symbol_for,
)
from symbol_classifier.dashboard_config import (
    IMAGE_SIZE,
    PREPROCESSING_OPTIONS,
    RESIZE_FILTERS,
)
from symbol_classifier.dashboard_runtime import read_json
from symbol_classifier.dataset_import_dashboard import render_dataset_import
from symbol_classifier.dataset_transform_dashboard import (
    render_dataset_mutations,
    render_gridline_comparison,
)
from symbol_classifier.dataset_versions import (
    available_training_datasets,
    dataset_details,
    dataset_version_label,
    dataset_versions_to_delete,
    delete_dataset_versions,
    set_dataset_display_name,
)


def render_dataset_browser():
    """Browse, name and manage datasets independently of model evaluation."""
    render_dataset_import()
    st.divider()
    browsing_datasets = available_training_datasets()
    if st.session_state.get("browsing_dataset_version") not in (
        None,
        *browsing_datasets,
    ):
        st.session_state.pop("browsing_dataset_version")
    browsing_dataset_version = st.selectbox(
        "Dataset bekijken",
        tuple(browsing_datasets),
        format_func=dataset_version_label,
        key="browsing_dataset_version",
    )
    browsing_data_dir = browsing_datasets[browsing_dataset_version]
    naming_metadata = read_json(browsing_data_dir.parent / "dataset_version.json")
    with st.form(f"name_dataset_{browsing_dataset_version}"):
        dataset_name = st.text_input(
            "Datasetnaam",
            value=naming_metadata.get("display_name", ""),
            max_chars=120,
            help="Deze naam verschijnt naast de datum in de datasetkeuzelijsten. Leeg laten toont alleen de datum.",
            key=f"dataset_display_name_{browsing_dataset_version}",
        )
        save_dataset_name = st.form_submit_button("Datasetnaam opslaan")
    if save_dataset_name:
        try:
            set_dataset_display_name(browsing_dataset_version, dataset_name)
        except (OSError, ValueError) as error:
            st.error(str(error))
        else:
            st.session_state["dataset_renamed_message"] = "Datasetnaam opgeslagen."
            st.rerun()
    browsing_details = dataset_details(browsing_data_dir)
    browsing_class_names = sorted(browsing_details["counts"]["train"])
    browsing_labels = [
        symbol_for(folder, browsing_details["symbols"])
        for folder in browsing_class_names
    ]
    with st.expander("Rasterlijnfilter inspecteren", expanded=False):
        render_gridline_comparison(browsing_datasets, browsing_dataset_version)
    st.caption(
        f"Dataset: {browsing_data_dir}. Deze keuze staat los van de geselecteerde modelrun."
    )
    version_metadata = read_json(browsing_data_dir.parent / "dataset_version.json")
    if version_metadata.get("transforms"):
        st.caption(
            "Transformaties: "
            + " → ".join(item["name"] for item in version_metadata["transforms"])
        )
        transform_info = version_metadata["transforms"][-1]
        processed_count = transform_info.get("processed_images", 0)
        changed_count = transform_info.get(
            "images_changed", transform_info.get("images_with_mask", 0)
        )
        st.info(
            f"Laatste transformatie: {changed_count} van {processed_count} classifierbeelden aangepast; {processed_count - changed_count} ongewijzigd. De bronpagina's onder images/ zijn onbewerkt."
        )
    if version_metadata.get("archive"):
        st.caption(
            f"Bronbestand: {version_metadata['archive']} · "
            f"Geïmporteerd: {version_metadata.get('imported_at', 'onbekend')}"
        )
    st.subheader("Klasseverdeling")
    st.write(
        f"Bekijk hoe de voorbeelden over de {len(browsing_class_names)} klassen zijn verdeeld."
    )
    train_counts = class_counts(browsing_data_dir / "train", browsing_class_names)
    validation_counts = class_counts(browsing_data_dir / "val", browsing_class_names)
    dataset_columns = st.columns(3)
    dataset_columns[0].metric("Trainingsbeelden", int(train_counts.sum()))
    dataset_columns[1].metric("Validatiebeelden", int(validation_counts.sum()))
    dataset_columns[2].metric(
        "Totaal beelden", int(train_counts.sum() + validation_counts.sum())
    )
    total_counts = train_counts + validation_counts
    selected_dataset = st.radio(
        "Datasetdeel",
        ("Totaal", "Training", "Validatie"),
        horizontal=True,
    )
    counts_by_dataset = {
        "Totaal": total_counts,
        "Training": train_counts,
        "Validatie": validation_counts,
    }
    selected_counts = counts_by_dataset[selected_dataset]
    st.pyplot(
        dataset_balance_figure(
            selected_counts,
            browsing_labels,
            f"Klasseverdeling — {selected_dataset.lower()}",
        ),
        width="content",
    )
    selected_total = int(selected_counts.sum())
    st.dataframe(
        [
            {
                "Klasse": folder,
                "Symbool": browsing_labels[index],
                "Aantal": int(selected_counts[index]),
                "Percentage": (
                    float(selected_counts[index] / selected_total)
                    if selected_total
                    else 0.0
                ),
            }
            for index, folder in enumerate(browsing_class_names)
        ],
        hide_index=True,
        width="stretch",
        column_config={
            "Percentage": st.column_config.ProgressColumn(
                format="percent", min_value=0, max_value=1
            )
        },
    )

    st.divider()
    st.subheader("Datasets verwijderen")
    selected_for_deletion = st.multiselect(
        "Selecteer datasets om te verwijderen",
        sorted(dataset_versions_to_delete(), reverse=True),
        format_func=dataset_version_label,
        placeholder="Klik om datasets te selecteren…",
        key="datasets_selected_for_deletion",
    )
    st.caption(
        "Verwijdert de gekozen datasets definitief, inclusief bronbeelden, annotaties en uitsneden. Getrainde modellen blijven bewaard."
    )
    if st.button(
        f"Verwijder geselecteerde datasets ({len(selected_for_deletion)})",
        type="primary",
        disabled=not selected_for_deletion,
        key="delete_selected_datasets",
    ):
        try:
            removed_datasets = delete_dataset_versions(selected_for_deletion)
        except (OSError, ValueError) as error:
            st.error(str(error))
        else:
            st.session_state["dataset_deleted_message"] = (
                f"{len(removed_datasets)} geselecteerde datasetversies verwijderd."
            )
            st.rerun()


def render_mutations():
    """Apply mutations to the browsing selection, creating a new dataset version."""
    mutation_datasets = available_training_datasets()
    mutation_selected = st.session_state.get("browsing_dataset_version")
    if mutation_selected not in mutation_datasets:
        mutation_selected = next(iter(mutation_datasets))
    render_dataset_mutations(mutation_datasets, mutation_selected)


def render_resize_comparison(
    class_names,
    data_dir,
    display_labels,
    selected_model,
    selected_model_path,
    symbols,
    trained_models,
    training_results,
    validation_results,
):
    """Compare crops from the evaluation dataset using explicit resize settings."""
    st.subheader("Twee datasetbeelden na resize vergelijken")
    st.write(
        "Vergelijk twee uitsneden vóór en na dezelfde resize die de classifier gebruikt. "
        "De modelstandaard gebruikt dezelfde TensorFlow-bilinearresize als training en evaluatie. "
        "Andere methodes zijn alleen vergelijkingsproeven."
    )
    comparison_controls = st.columns(3)
    comparison_split = comparison_controls[0].radio(
        "Datasetdeel",
        ("Training", "Validatie"),
        horizontal=True,
        key="resize_comparison_split",
    )
    if st.session_state.get("resize_comparison_filter") not in (None, *RESIZE_FILTERS):
        st.session_state.pop("resize_comparison_filter")
    resize_filter_label = comparison_controls[1].selectbox(
        "Resize-methode",
        tuple(RESIZE_FILTERS),
        key="resize_comparison_filter",
    )
    comparison_preprocessing = st.selectbox(
        "Beeldbewerking vóór resize", PREPROCESSING_OPTIONS, key="resize_preprocessing"
    )
    difference_strength = comparison_controls[2].slider(
        "Diff versterken",
        min_value=1.0,
        max_value=10.0,
        value=4.0,
        step=0.5,
    )
    comparison_directory = data_dir / (
        "train" if comparison_split == "Training" else "val"
    )
    error_images_by_class = {}
    prediction_image_labels = {}
    if trained_models:
        error_results = (
            training_results if comparison_split == "Training" else validation_results
        )
        for index in range(len(error_results["actual"])):
            folder = error_results["class_names"][error_results["actual"][index]]
            path = Path(error_results["file_paths"][index])
            if error_results["actual"][index] != error_results["predicted"][index]:
                error_images_by_class.setdefault(folder, []).append(path)
            prediction_image_labels[path] = (
                f"{path.name}: {display_labels[error_results['actual'][index]]} → "
                f"{display_labels[error_results['predicted'][index]]}"
            )
        st.caption(
            f"{sum(len(paths) for paths in error_images_by_class.values())} fouten in {comparison_split.lower()} · "
            f"{selected_model['model_name']} / {selected_model['run_id']} · modelstandaardresize."
        )
    class_labels = {
        folder: f"{symbol_for(folder, symbols)} ({folder})" for folder in class_names
    }
    selection_columns = st.columns(2)
    selected_paths = {}
    for side, default_symbol, column in zip(("a", "b"), ("-", "*"), selection_columns):
        with column:
            only_errors = st.checkbox(
                f"Alleen fout voorspelde beelden {side.upper()}",
                key=f"resize_comparison_only_errors_{side}",
                disabled=not trained_models,
                help="Deze filter geldt alleen voor deze kolom. Uitgevinkt kun je ook goed voorspelde beelden kiezen.",
            ) and bool(trained_models)
            comparison_classes = (
                [folder for folder in class_names if folder in error_images_by_class]
                if only_errors
                else class_names
            )
            class_key = f"resize_comparison_class_{side}"
            image_key = f"resize_comparison_image_{side}"
            if st.session_state.get(class_key) not in (None, *comparison_classes):
                st.session_state.pop(class_key)
            default_index = next(
                (
                    index
                    for index, folder in enumerate(comparison_classes)
                    if symbol_for(folder, symbols) == default_symbol
                ),
                0,
            )
            selected_class = st.selectbox(
                f"Klasse {side.upper()}",
                comparison_classes,
                index=default_index,
                format_func=lambda folder: class_labels[folder],
                key=class_key,
                disabled=not comparison_classes,
            )
            images = (
                error_images_by_class.get(selected_class, [])
                if only_errors
                else project_images(comparison_directory / selected_class)
                if selected_class is not None
                else []
            )
            if st.session_state.get(image_key) not in (None, *images):
                st.session_state.pop(image_key)
            selected_paths[side] = st.selectbox(
                f"Afbeelding {side.upper()}",
                images,
                format_func=lambda path: prediction_image_labels.get(path, path.name),
                key=image_key,
                disabled=not images,
            )
            if only_errors and not images:
                st.info(
                    "Geen fouten in dit datasetdeel. Zet deze filter uit of kies een ander datasetdeel."
                )
    first_path, second_path = selected_paths["a"], selected_paths["b"]

    if first_path and second_path:
        first_image = load_rgb_image(first_path)
        second_image = load_rgb_image(second_path)
        original_columns = st.columns(2)
        original_columns[0].image(
            first_image,
            caption=f"A origineel — {first_image.width}×{first_image.height}",
            width=240,
        )
        original_columns[1].image(
            second_image,
            caption=f"B origineel — {second_image.width}×{second_image.height}",
            width=240,
        )
        comparison = resize_comparison(
            preprocess_dataset_image(first_image, comparison_preprocessing),
            preprocess_dataset_image(second_image, comparison_preprocessing),
            RESIZE_FILTERS[resize_filter_label],
            difference_strength,
        )
        resized_columns = st.columns(2)
        resized_columns[0].image(
            comparison["resized_first"], caption="A na resize — 128×128", width=256
        )
        resized_columns[1].image(
            comparison["resized_second"], caption="B na resize — 128×128", width=256
        )
        st.caption(
            f"Verhouding breedte/hoogte: A {first_image.width / first_image.height:.2f} → 1.00; "
            f"B {second_image.width / second_image.height:.2f} → 1.00. "
            "Deze resize rekt de beelden uit naar een vierkant; papierlijnen worden mee uitgerekt."
        )
        if st.checkbox(
            "Toon ook resize met behoud van verhouding",
            key="resize_show_aspect_preserved",
        ):
            aspect_columns = st.columns(2)
            for column, image, label in zip(
                aspect_columns, (first_image, second_image), ("A", "B")
            ):
                pixels = np.asarray(image.convert("RGB"))
                border = np.concatenate(
                    (pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1])
                )
                background = tuple(np.median(border, axis=0).astype(int).tolist())
                padded = ImageOps.pad(
                    image,
                    IMAGE_SIZE,
                    method=Image.Resampling.BILINEAR,
                    color=background,
                )
                column.image(
                    padded,
                    caption=f"{label} verhouding behouden, aangevuld met papierkleur",
                    width=256,
                )
            st.caption(
                "Dit is alleen een vormvergelijking. Het huidige model is getraind op uitgerekte beelden; een eerlijke test van deze alternatieve resize vraagt een nieuwe training."
            )
        if trained_models and st.button("Voorspel A en B na resize"):
            inference_model = load_inference_model(
                str(selected_model_path), selected_model_path.stat().st_mtime_ns
            )
            predictions = inference_model.predict(
                np.stack([comparison["first_pixels"], comparison["second_pixels"]]),
                verbose=0,
            )
            prediction_columns = st.columns(2)
            for column, probabilities in zip(prediction_columns, predictions):
                top = np.argsort(probabilities)[::-1][:3]
                column.dataframe(
                    [
                        {
                            "Symbool": display_labels[index],
                            "Modelscore": float(probabilities[index]),
                        }
                        for index in top
                    ],
                    hide_index=True,
                )

        metric_columns = st.columns(4)
        metric_columns[0].metric(
            "Gemiddeld pixelverschil",
            f"{comparison['mean_absolute_difference']:.1%}",
        )
        metric_columns[1].metric(
            "Contrast-cosinus",
            f"{comparison['contrast_cosine_similarity']:.1%}",
            help="Hoger betekent dat de contrastpatronen op dezelfde posities meer op elkaar lijken.",
        )
        metric_columns[2].metric(
            "Voorgrond-overlap (IoU)",
            f"{comparison['foreground_iou']:.1%}",
        )
        metric_columns[3].metric(
            "Voorgrond A / B",
            (
                f"{comparison['first_foreground_fraction']:.1%} / "
                f"{comparison['second_foreground_fraction']:.1%}"
            ),
        )
        difference_columns = st.columns(2)
        difference_columns[0].image(
            comparison["difference_image"],
            caption="Contrastverschil — wit betekent meer verschil",
            width=320,
        )
        difference_columns[1].image(
            comparison["overlay_image"],
            caption="Overlay — A rood, B cyaan, overlap wit",
            width=320,
        )
        st.caption(
            f"Schaalfactor A: {IMAGE_SIZE[0] / first_image.width:.2f}× breed en "
            f"{IMAGE_SIZE[1] / first_image.height:.2f}× hoog. "
            f"Schaalfactor B: {IMAGE_SIZE[0] / second_image.width:.2f}× breed en "
            f"{IMAGE_SIZE[1] / second_image.height:.2f}× hoog."
        )
