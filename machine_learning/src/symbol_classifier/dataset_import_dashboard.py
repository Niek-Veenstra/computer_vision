"""Import datasets directly from the dashboard."""

from pathlib import Path
import tempfile
import zipfile

import streamlit as st

from dataset.util.import_symbol_dataset import import_dataset
from symbol_classifier.dataset_versions import VERSIONS_DIR, dataset_details, dataset_version_label


def render_dataset_import() -> None:
    st.subheader("Dataset toevoegen")
    mode = st.radio("Importeren vanuit", ("ZIP uploaden", "Lokale map of ZIP"), horizontal=True, key="dataset_import_mode")
    upload = None
    source_path = ""
    if mode == "ZIP uploaden":
        upload = st.file_uploader("Kies een dataset-ZIP", type=["zip"], key="dataset_import_zip")
        ready = upload is not None
    else:
        source_path = st.text_input("Pad naar datasetmap of ZIP", key="dataset_import_path")
        st.caption("Kies de map met images/, labels/ en classes.txt, of plak het volledige pad naar de ZIP.")
        ready = bool(source_path.strip())
    st.caption("Elke import wordt een aparte dataset met het tijdstip van toevoegen, ook bij identieke inhoud.")
    if not st.button("Importeer dataset", type="primary", disabled=not ready):
        return
    try:
        with st.spinner("Dataset kopiëren en symbooluitsneden maken…"):
            if upload is not None:
                VERSIONS_DIR.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(prefix=".upload-", dir=VERSIONS_DIR) as temporary:
                    source = Path(temporary) / Path(upload.name).name
                    source.write_bytes(upload.getvalue())
                    destination = import_dataset(source)
            else:
                source = Path(source_path.strip().strip('"'))
                if not source.exists():
                    raise FileNotFoundError(f"Bestand of map bestaat niet: {source}")
                destination = import_dataset(source)
            details = dataset_details(destination / "classifier")
        counts = {name: sum(values.values()) for name, values in details["counts"].items()}
        st.session_state["pending_imported_dataset"] = destination.name
        st.session_state["dataset_imported_message"] = (
            f"Dataset {dataset_version_label(destination.name)} toegevoegd: "
            f"{counts['train']} training, {counts['val']} validatie."
        )
        st.rerun()
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        st.error(f"Importeren mislukt: {error}")
