"""Inspect raster-line filters and build ordered dataset mutation chains."""

from pathlib import Path
import tempfile
import uuid
import zipfile

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from dataset.util.compare_gridline_techniques import TECHNIQUE_LABELS, preview_technique
from dataset.util.import_symbol_dataset import import_dataset
from dataset.util.transform_dataset_pipeline import RANDOM_LINE_DEFAULTS, apply_mutation, transform_dataset_pipeline
from symbol_classifier.dataset_versions import (
    VERSIONS_DIR,
    dataset_details,
    dataset_version_label,
)


def render_gridline_comparison(datasets: dict[str, Path], selected: str) -> None:
    st.subheader("Rasterlijntechnieken vergelijken")
    st.caption(
        "Dit is alleen een inspectievoorbeeld; de dataset blijft ongewijzigd. "
        "Wit in het masker toont welke pixels de techniek vervangt."
    )
    versions = tuple(datasets)
    index = versions.index(selected) if selected in datasets else 0
    version = st.selectbox(
        "Datasetversie",
        versions,
        index=index,
        format_func=dataset_version_label,
        key="gridline_preview_version",
    )
    source = datasets[version]
    split = st.radio("Datasetdeel", ("val", "train"), horizontal=True, key="gridline_preview_split")
    symbols = (source.parent / "classes.txt").read_text(encoding="utf-8").splitlines()
    available = [
        (symbol, f"class_{index}")
        for index, symbol in enumerate(symbols)
        if (source / split / f"class_{index}").is_dir()
    ]
    if not available:
        st.info("Geen klassen gevonden in dit datasetdeel.")
        return
    labels = [item[0] for item in available]
    chosen_symbol = st.selectbox(
        "Symboolklasse", labels, key="gridline_preview_class"
    )
    class_folder = available[labels.index(chosen_symbol)][1]
    examples = sorted((source / split / class_folder).glob("*.png"))
    if not examples:
        st.info("Deze klasse heeft geen PNG-crops in deze split.")
        return
    example = st.selectbox(
        "Voorbeeldcrop", examples, format_func=lambda path: path.name,
        key="gridline_preview_image",
    )
    controls = st.columns(4)
    hough_parameters = {
        "min_length": float(controls[0].number_input(
            "Hough: min. lengte", 0.1, 1.0, 0.65, 0.05, key="gridline_hough_length"
        )),
        "max_angle": float(controls[1].number_input(
            "Hough: hoek (°)", 0.0, 44.0, 10.0, 1.0, key="gridline_hough_angle"
        )),
        "line_width": int(controls[2].number_input(
            "Hough: maskerdikte", 1, 31, 7, 2, key="gridline_hough_width"
        )),
        "ink_contrast": float(controls[3].number_input(
            "Hough: inktbescherming", 1.0, 255.0, 100.0, 5.0,
            key="gridline_hough_contrast",
        )),
    }
    controls = st.columns(4)
    block_options = list(range(3, 64, 2))
    morphology_parameters = {
        "min_length": float(controls[0].number_input(
            "Morfologie: min. lijnlengte", 0.05, 0.8, 0.22, 0.03,
            key="gridline_morph_length",
        )),
        "adaptive_block": controls[1].selectbox(
            "Morfologie: lokaal venster", block_options, index=14,
            key="gridline_morph_block",
        ),
        "adaptive_c": int(controls[2].number_input(
            "Morfologie: drempelcorrectie", -10, 30, 8, 1,
            key="gridline_morph_c",
        )),
        "saturation_limit": int(controls[3].number_input(
            "Inktbescherming: kleurverzadiging", 0, 255, 38, 5,
            key="gridline_morph_saturation",
        )),
        "ink_contrast": int(st.number_input(
            "Inktbescherming: grijs contrast", 0, 255, 58, 5,
            key="gridline_morph_ink",
        )),
    }
    with Image.open(example) as image:
        original = image.convert("RGB")
    columns = st.columns(5)
    columns[0].image(original, caption=f"Origineel · klasse {chosen_symbol}", width=180)
    for column, (key, label) in zip(columns[1:], TECHNIQUE_LABELS.items()):
        try:
            cleaned, mask = preview_technique(
                original,
                key,
                hough_parameters=hough_parameters,
                morphology_parameters=morphology_parameters,
            )
        except (ValueError, cv2.error) as error:
            column.error(str(error))
            continue
        changed = int(np.count_nonzero(np.asarray(mask)))
        total = original.width * original.height
        column.image(cleaned, caption=label, width=180)
        column.caption(f"Masker: {changed} pixels ({changed / total:.1%})")
        column.image(mask, caption="Wit = vervangen", width=180)


MUTATION_LABELS = {
    "random_lines": "Willekeurige lijnen toevoegen (alleen training)",
    "grayscale_autocontrast": "Grijswaarden + autocontrast",
    "hough_telea": "Rasterlijnen verwijderen: Hough + Telea",
    "morph_telea": "Rasterlijnen verwijderen: morfologie + Telea",
    "morph_ns": "Rasterlijnen verwijderen: morfologie + Navier–Stokes",
    "morph_ink_protected": "Rasterlijnen verwijderen: morfologie + inktbescherming",
}


def _default_parameters(name: str) -> dict:
    if name == "random_lines":
        return dict(RANDOM_LINE_DEFAULTS)
    if name == "grayscale_autocontrast":
        return {"cutoff": 1}
    if name == "hough_telea":
        return {"min_length": 0.65, "max_angle": 10, "line_width": 7, "ink_contrast": 100}
    return {
        "min_length": 0.22,
        "adaptive_block": 31,
        "adaptive_c": 8,
        "saturation_limit": 38,
        "ink_contrast": 58,
    }


def _edit_parameters(name: str, parameters: dict, key: str) -> dict:
    if name == "random_lines":
        parameters = {**RANDOM_LINE_DEFAULTS, **parameters}
        st.caption(
            "Voegt lijnen toe aan trainingsbeelden. Deze stap slaat validatie over. "
            "De lijnen worden vast opgeslagen; ze veranderen niet per trainingsepoch."
        )
        left, right = st.columns(2)
        parameters['min_lines'], parameters['max_lines'] = left.slider(
            'Aantal lijnen per afbeelding', 1, 20,
            (parameters['min_lines'], parameters['max_lines']), key=f'{key}_count',
        )
        parameters['min_width_percent'], parameters['max_width_percent'] = right.slider(
            'Lijndikte (% van de kortste beeldzijde)', 0.1, 20.0,
            (float(parameters['min_width_percent']), float(parameters['max_width_percent'])),
            step=0.1, key=f'{key}_width_percent',
        )
        parameters['min_width_pixels'] = int(left.number_input(
            'Minimale lijndikte (pixels)', 1, 20, int(parameters['min_width_pixels']),
            key=f'{key}_minimum_pixels',
        ))
        ranges = parameters.get('angle_ranges') or [[parameters['min_angle'], parameters['max_angle']]]
        range_count = int(right.number_input(
            'Aantal hoekbereiken', 1, 6, len(ranges), key=f'{key}_angle_range_count',
        ))
        selected_ranges = []
        weights = parameters.get('angle_weights') or [1.0] * len(ranges)
        selected_weights = []
        for index in range(range_count):
            current_range = ranges[index] if index < len(ranges) else [80.0, 90.0]
            selected_ranges.append(list(right.slider(
                f'Hoekbereik {index + 1} (graden)', 0.0, 180.0,
                (float(current_range[0]), float(current_range[1])),
                step=1.0, key=f'{key}_angle_range_{index}',
            )))
            selected_weights.append(float(right.number_input(
                f'Gewicht hoekbereik {index + 1}', 0.0, 100.0,
                float(weights[index]) if index < len(weights) else 1.0,
                step=1.0, key=f'{key}_angle_weight_{index}',
            )))
        parameters['angle_ranges'] = selected_ranges
        parameters['angle_weights'] = selected_weights
        total_weight = sum(selected_weights)
        if total_weight:
            right.caption('Verdeling: ' + ' · '.join(
                f'{low:g}–{high:g}°: {weight / total_weight:.1%}'
                for (low, high), weight in zip(selected_ranges, selected_weights)
            ))
        else:
            right.error('Geef minstens één hoekbereik een gewicht groter dan 0.')
        right.caption('Gewichten 80 en 20 geven 80% en 20% kans per lijn. Gewicht 0 schakelt een bereik uit. De werkelijke aantallen variëren door toeval; binnen een bereik is de hoek willekeurig. 0° = horizontaal, 90° = verticaal.')
        parameters['min_intensity'], parameters['max_intensity'] = left.slider(
            'Kleurintensiteit (0 = donker, 255 = licht)', 0, 255,
            (parameters['min_intensity'], parameters['max_intensity']), key=f'{key}_intensity',
        )
        parameters['grayscale_probability'] = right.slider(
            'Aandeel grijze lijnen (%)', 0, 100,
            round(parameters['grayscale_probability'] * 100), step=5, key=f'{key}_gray_share',
        ) / 100
        parameters['seed'] = int(left.number_input(
            'Seed (ander getal = andere lijnen)', 0, 2**32 - 1,
            int(parameters['seed']), key=f'{key}_seed',
        ))
        st.caption('Overige lijnen krijgen een willekeurige RGB-kleur. Dezelfde seed geeft dezelfde preview en opgeslagen beelden.')
    elif name == "grayscale_autocontrast":
        parameters["cutoff"] = float(st.number_input(
            "Autocontrast afsnijden (%)", 0.0, 10.0,
            float(parameters.get("cutoff", 1)), 0.5, key=f"{key}_cutoff",
        ))
    elif name == "hough_telea":
        controls = st.columns(4)
        parameters["min_length"] = float(controls[0].number_input(
            "Min. lijnlengte (fractie)", 0.1, 1.0,
            float(parameters.get("min_length", 0.65)), 0.05,
            key=f"{key}_min_length",
        ))
        parameters["max_angle"] = float(controls[1].number_input(
            "Hoekafwijking (°)", 0.0, 44.0,
            float(parameters.get("max_angle", 10)), 1.0,
            key=f"{key}_angle",
        ))
        parameters["line_width"] = int(controls[2].number_input(
            "Maskerdikte", 1, 51, int(parameters.get("line_width", 7)), 2,
            key=f"{key}_width",
        ))
        parameters["ink_contrast"] = float(controls[3].number_input(
            "Inktbescherming", 1.0, 255.0,
            float(parameters.get("ink_contrast", 100)), 5.0,
            key=f"{key}_ink",
        ))
    else:
        controls = st.columns(4)
        parameters["min_length"] = float(controls[0].number_input(
            "Min. rasterlijnlengte (fractie)", 0.05, 0.8,
            float(parameters.get("min_length", 0.22)), 0.03,
            key=f"{key}_min_length",
        ))
        block_options = list(range(3, 64, 2))
        current_block = int(parameters.get("adaptive_block", 31))
        parameters["adaptive_block"] = controls[1].selectbox(
            "Lokaal venster", block_options,
            index=block_options.index(current_block) if current_block in block_options else 14,
            key=f"{key}_block",
        )
        parameters["adaptive_c"] = int(controls[2].number_input(
            "Drempelcorrectie", -10, 30, int(parameters.get("adaptive_c", 8)), 1,
            key=f"{key}_adaptive_c",
        ))
        parameters["saturation_limit"] = int(controls[3].number_input(
            "Kleurinkt beschermen", 0, 255,
            int(parameters.get("saturation_limit", 38)), 5,
            key=f"{key}_saturation",
        ))
        parameters["ink_contrast"] = int(st.number_input(
            "Grijze inkt beschermen (contrast)", 0, 255,
            int(parameters.get("ink_contrast", 58)), 5,
            key=f"{key}_gray_ink",
        ))
    return parameters


def render_dataset_mutations(datasets: dict[str, Path], selected: str) -> None:
    st.subheader("Mutatieketen")
    st.caption(
        "Voeg bewerkingen in de gewenste volgorde toe. Toepassen maakt een nieuwe "
        "gedateerde dataset; de bron blijft intact."
    )
    source_kind = st.radio(
        "Datasetbron", ("Bestaande dataset", "ZIP uploaden"), horizontal=True,
        key="mutation_source_kind",
    )
    source = None
    upload = None
    if source_kind == "Bestaande dataset":
        versions = tuple(datasets)
        default_index = versions.index(selected) if selected in datasets else 0
        version = st.selectbox(
            "Bronversie", versions, index=default_index,
            format_func=dataset_version_label, key="mutation_source_version",
        )
        source = datasets[version]
    else:
        upload = st.file_uploader(
            "Label Studio dataset-ZIP", type=["zip"], key="mutation_source_zip"
        )
        st.caption("De ZIP wordt eerst geïmporteerd. Willekeurige lijnen worden alleen op training toegepast; overige stappen op train en validatie.")

    chain = st.session_state.setdefault("dataset_mutation_chain", [])
    columns = st.columns([3, 1])
    new_operation = columns[0].selectbox(
        "Mutatie toevoegen", tuple(MUTATION_LABELS),
        format_func=MUTATION_LABELS.__getitem__, key="mutation_add_choice",
    )
    if columns[1].button("Toevoegen", key="mutation_add_button"):
        chain.append({
            "id": uuid.uuid4().hex,
            "name": new_operation,
            "parameters": _default_parameters(new_operation),
        })
        st.rerun()

    operations = []
    for index, item in enumerate(chain):
        item_id = item.setdefault("id", uuid.uuid4().hex)
        name = item["name"]
        with st.expander(f"Stap {index + 1}: {MUTATION_LABELS[name]}", expanded=True):
            controls = st.columns([4, 1, 1, 1])
            new_name = controls[0].selectbox(
                "Bewerking", tuple(MUTATION_LABELS),
                index=tuple(MUTATION_LABELS).index(name),
                format_func=MUTATION_LABELS.__getitem__, key=f"mutation_{item_id}_name",
            )
            if new_name != name:
                item["name"] = new_name
                item["parameters"] = _default_parameters(new_name)
                st.rerun()
            if controls[1].button("↑", key=f"mutation_{item_id}_up", disabled=index == 0):
                chain[index - 1], chain[index] = chain[index], chain[index - 1]
                st.rerun()
            if controls[2].button("↓", key=f"mutation_{item_id}_down", disabled=index == len(chain) - 1):
                chain[index + 1], chain[index] = chain[index], chain[index + 1]
                st.rerun()
            if controls[3].button("Verwijder", key=f"mutation_{item_id}_remove"):
                chain.pop(index)
                st.rerun()
            item["parameters"] = _edit_parameters(
                name, item["parameters"], f"mutation_{item_id}_{name}"
            )
            operations.append({"name": name, "parameters": dict(item["parameters"])})

    if source is not None and operations:
        images = [
            path
            for split in ("train", "val")
            for path in sorted((source / split).rglob("*.png"))
        ]
        if images:
            example = st.selectbox(
                "Voorbeeld voor de volledige keten", images,
                format_func=lambda path: str(path.relative_to(source)),
                key="mutation_preview_image",
            )
            with Image.open(example) as image:
                original = image.convert("RGB")
            preview = original
            relative = example.relative_to(source)
            try:
                for operation_index, operation in enumerate(operations):
                    preview = apply_mutation(
                        preview, operation, image_key=relative.as_posix(),
                        split=relative.parts[0], operation_index=operation_index,
                    )
            except (ValueError, cv2.error) as error:
                st.error(f'Preview mislukt: {error}')
                return
            left, right = st.columns(2)
            left.image(original, caption="Origineel", width=280)
            right.image(preview, caption="Na de volledige keten", width=280)
            st.caption("De preview voert de mutaties van boven naar beneden uit.")
            if relative.parts[0] == 'val' and any(op['name'] == 'random_lines' for op in operations):
                st.caption('Validatievoorbeeld: de stap willekeurige lijnen wordt hier overgeslagen. Kies een train-afbeelding om de lijnen te zien.')

    st.caption("Rasterlijnfilters kunnen rechte symbolen aantasten. Controleer de preview zorgvuldig.")
    disabled = not operations or (source is None and upload is None)
    if st.button("Pas keten toe op nieuwe dataset", type="primary", disabled=disabled):
        progress_bar = st.progress(0, text="Dataset voorbereiden…")

        def progress(done: int, total: int) -> None:
            progress_bar.progress(done / total, text=f"Mutaties toepassen: {done}/{total} afbeeldingen")

        try:
            if source is not None:
                destination = transform_dataset_pipeline(source, operations, progress=progress)
            else:
                VERSIONS_DIR.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(prefix=".mutation-upload-", dir=VERSIONS_DIR) as temporary:
                    temporary_path = Path(temporary)
                    archive = temporary_path / Path(upload.name).name
                    archive.write_bytes(upload.getvalue())
                    imported = import_dataset(archive, versions_dir=temporary_path / "imported")
                    destination = transform_dataset_pipeline(
                        imported / "classifier", operations, progress=progress
                    )
            details = dataset_details(destination / "classifier")
            st.session_state["pending_imported_dataset"] = destination.name
            st.session_state["dataset_imported_message"] = (
                f"Mutatiedataset {dataset_version_label(destination.name)} gemaakt: "
                f"{sum(details['counts']['train'].values())} training en "
                f"{sum(details['counts']['val'].values())} validatiebeelden."
            )
            st.session_state["dataset_mutation_chain"] = []
            st.rerun()
        except (OSError, ValueError, zipfile.BadZipFile, cv2.error) as error:
            st.error(f"Mutaties toepassen mislukt: {error}")
        finally:
            progress_bar.empty()
