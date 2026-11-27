"""Preview and apply preprocessing to complete classifier datasets."""

from pathlib import Path
import tempfile
import zipfile

from PIL import Image
import numpy as np
import cv2
import streamlit as st

from dataset.util.compare_gridline_techniques import TECHNIQUE_LABELS, preview_technique
from dataset.util.import_symbol_dataset import import_dataset
from dataset.util.remove_paper_lines import remove_paper_lines
from dataset.util.transform_classifier_dataset import transform_dataset
from symbol_classifier.dataset_versions import VERSIONS_DIR, dataset_details, dataset_version_label


def render_gridline_comparison(datasets: dict[str, Path], selected: str) -> None:
    st.subheader("Rasterlijntechnieken vergelijken")
    st.caption("Voorbeelden op één crop per keer; er wordt geen dataset aangepast. Wit in het masker betekent dat de techniek pixels vervangt.")
    preferred = "20261125-111856-838560"
    versions = tuple(datasets)
    index = versions.index(preferred) if preferred in datasets else versions.index(selected)
    version = st.selectbox("Bronversie", versions, index=index,
                           format_func=dataset_version_label, key="gridline_preview_version")
    source = datasets[version]
    split = st.radio("Split", ("val", "train"), horizontal=True, key="gridline_preview_split")
    symbols = (source.parent / "classes.txt").read_text(encoding="utf-8").splitlines()
    available = [(symbol, f"class_{i}") for i, symbol in enumerate(symbols)
                 if (source / split / f"class_{i}").is_dir()]
    labels = [item[0] for item in available]
    default_class = next((i for i, item in enumerate(available) if item[0] == "4"), 0)
    chosen_symbol = st.selectbox("Symboolklasse", labels, index=default_class,
                                 key="gridline_preview_class")
    class_folder = available[labels.index(chosen_symbol)][1]
    examples = sorted((source / split / class_folder).glob("*.png"))
    if not examples:
        st.info("Deze klasse heeft geen PNG-crops in deze split.")
        return
    example = st.selectbox("Voorbeeldcrop", examples, format_func=lambda path: path.name,
                           key="gridline_preview_image")
    controls = st.columns(4)
    hough_parameters = {
        "min_length": float(controls[0].number_input("Hough: min. lengte", 0.1, 1.0, 0.65, 0.05, key="gridline_hough_length")),
        "max_angle": float(controls[1].number_input("Hough: hoek (°)", 0.0, 44.0, 10.0, 1.0, key="gridline_hough_angle")),
        "line_width": int(controls[2].number_input("Hough: maskerdikte", 1, 31, 7, 2, key="gridline_hough_width")),
        "ink_contrast": float(controls[3].number_input("Hough: inktbescherming", 1.0, 255.0, 100.0, 5.0, key="gridline_hough_contrast")),
    }
    controls2 = st.columns(4)
    morphology_parameters = {
        "min_length": float(controls2[0].number_input("Morfologie: min. lijnlengte", 0.05, 0.8, 0.22, 0.03, key="gridline_morph_length")),
        "adaptive_block": int(controls2[1].number_input("Morfologie: lokaal venster", 3, 63, 31, 2, key="gridline_morph_block")),
        "adaptive_c": int(controls2[2].number_input("Morfologie: drempelcorrectie", -10, 30, 8, 1, key="gridline_morph_c")),
        "saturation_limit": int(controls2[3].number_input("Inktbescherming: kleurverzadiging", 0, 255, 38, 5, key="gridline_morph_saturation")),
    }
    with Image.open(example) as image:
        original = image.convert("RGB")
    original_col, *method_cols = st.columns(5)
    original_col.image(original, caption=f"Origineel · klasse {chosen_symbol} · {example.name}", width=180)
    for column, (key, label) in zip(method_cols, TECHNIQUE_LABELS.items()):
        try:
            cleaned, mask = preview_technique(
                original, key, hough_parameters=hough_parameters,
                morphology_parameters=morphology_parameters,
            )
        except (ValueError, cv2.error) as error:
            column.error(str(error))
            continue
        changed = int(np.count_nonzero(np.asarray(mask)))
        total = original.width * original.height
        column.image(cleaned, caption=label, width=180)
        column.caption(f"Masker: {changed} px ({changed / total:.1%})")
        column.image(mask, caption="Wit = vervangen", width=180)


def render_dataset_transformation(datasets: dict[str, Path], selected: str) -> None:
    with st.expander("Rasterlijntechnieken vergelijken", expanded=True):
        render_gridline_comparison(datasets, selected)
    with st.expander("Dataset transformeren — papierlijnen verwijderen"):
        source_kind = st.radio("Bron voor transformatie", ("Bestaande dataset", "ZIP uploaden"), horizontal=True, key="transform_source_kind")
        upload = None
        source = None
        if source_kind == "Bestaande dataset":
            version = st.selectbox("Dataset voor transformatie", tuple(datasets), index=list(datasets).index(selected), format_func=dataset_version_label, key="transform_source_version")
            source = datasets[version]
        else:
            upload = st.file_uploader("Upload dataset voor transformatie", type=["zip"], key="transform_source_zip")
            st.caption("Upload een Label Studio YOLO-with-images-export. De trainings- en validatiecrops worden eerst gemaakt.")
        columns = st.columns(4)
        parameters = {
            "min_length": float(columns[0].number_input("Minimale lijnlengte (fractie)", min_value=0.1, max_value=1.0, value=0.65, step=0.05, key="transform_min_length")),
            "max_angle": float(columns[1].number_input("Maximale hoekafwijking (°)", min_value=0.0, max_value=44.0, value=10.0, step=1.0, key="transform_max_angle")),
            "line_width": int(columns[2].number_input("Lijnbreedte (pixels)", min_value=1, max_value=51, value=7, step=2, key="transform_line_width")),
            "ink_contrast": float(columns[3].number_input("Inktbescherming (contrast)", min_value=1.0, max_value=255.0, value=100.0, step=5.0, key="transform_ink_contrast")),
        }
        st.caption("Verwerkt alle classifierbeelden in training én validatie. De split en labels blijven gelijk. Bronpagina's blijven onbewerkt. Controleer het voorbeeld: rechte symbolen kunnen op papierlijnen lijken.")
        if source is not None:
            examples = sorted(source.rglob("*.png"))
            example = st.selectbox("Voorbeeld voor lijnfilter", examples, format_func=lambda path: str(path.relative_to(source)), key="transform_example")
            if st.button("Toon filtervoorbeeld"):
                with Image.open(example) as image:
                    original = image.convert("RGB")
                cleaned, mask = remove_paper_lines(original, **parameters)
                changed_pixels = int(np.count_nonzero(np.any(np.asarray(original) != np.asarray(cleaned), axis=2)))
                st.caption(f"Aangepaste pixels: {changed_pixels} van {original.width * original.height}.")
                if not changed_pixels:
                    st.info("Dit voorbeeld blijft ongewijzigd: met deze instellingen is geen papierlijn gevonden die veilig kan worden verwijderd.")
                preview = st.columns(3)
                preview[0].image(original, caption="Origineel", width=220)
                preview[1].image(cleaned, caption="Na lijnfilter", width=220)
                preview[2].image(mask, caption="Wit = vervangen pixels", width=220)
        if st.button("Maak getransformeerde dataset", type="primary", disabled=source is None and upload is None):
            bar = st.progress(0, text="Dataset voorbereiden…")
            def progress(done, total):
                bar.progress(done / total, text=f"Papierlijnen verwijderen: {done}/{total} beelden")
            try:
                with st.spinner("Nieuwe dataset maken…"):
                    if source is None:
                        VERSIONS_DIR.mkdir(parents=True, exist_ok=True)
                        with tempfile.TemporaryDirectory(prefix=".transform-upload-", dir=VERSIONS_DIR) as temporary:
                            temporary = Path(temporary)
                            archive = temporary / Path(upload.name).name
                            archive.write_bytes(upload.getvalue())
                            imported = import_dataset(archive, versions_dir=temporary / "imported")
                            destination = transform_dataset(imported / "classifier", progress=progress, **parameters)
                    else:
                        destination = transform_dataset(source, progress=progress, **parameters)
                details = dataset_details(destination / "classifier")
                st.session_state["pending_imported_dataset"] = destination.name
                st.session_state["dataset_imported_message"] = (
                    f"Getransformeerde dataset {dataset_version_label(destination.name)} gemaakt: "
                    f"{sum(details['counts']['train'].values())} training en {sum(details['counts']['val'].values())} validatie."
                )
                st.rerun()
            except (OSError, ValueError, zipfile.BadZipFile) as error:
                st.error(f"Transformatie mislukt: {error}")
            finally:
                bar.empty()
