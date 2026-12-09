"""Streamlit controls for supplied relation datasets and isolated MLP runs."""

import json
from datetime import datetime
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import streamlit as st
from matplotlib.patches import Rectangle

from .dataset import DATA_ROOT, read_dataset
from .model_training import PROJECT_ROOT, RUNS_ROOT, start_training
from .plots import confusion_figure


def _read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def render_dataset():
    """Validate uploaded relation pairs and return the selected dataset and path."""
    with st.expander("Datasetformaat"):
        st.markdown(
            "Gebruik een JSON-object met `schema_version: 1` en twee lijsten: `train` en `val`. "
            "Elk paar bevat `source_box` en `target_box` (elk vier xyxy-getallen), en `label` "
            "(`RIGHT`, `SUPERSCRIPT` of `NONE`; ook indices 0, 1, 2 zijn toegestaan). "
            "Optioneel: `expression_id` op ieder paar. Dezelfde expressie mag niet in beide splits staan. "
            "Alle drie relaties zijn vereist in training. Splits worden behouden."
        )
        st.caption(
            "Plaats bestanden onder ml_data/spatial_relations/ of upload hieronder je gelabelde JSON. Er worden geen trainingsvoorbeelden gegenereerd."
        )
    uploaded = st.file_uploader(
        "Relatiedataset uploaden", type=["json"], key="spatial_upload"
    )
    if uploaded is not None:
        try:
            read_dataset(uploaded.getvalue())
        except (ValueError, TypeError) as error:
            st.error(f"Ongeldige dataset: {error}")
        else:
            if st.button("Bewaar relatiedataset", key="spatial_save_upload"):
                root = PROJECT_ROOT / DATA_ROOT
                root.mkdir(parents=True, exist_ok=True)
                path = root / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
                with path.open("xb") as file:
                    file.write(uploaded.getvalue())
                st.session_state["spatial_dataset"] = str(path)
                st.success("Relatiedataset opgeslagen.")
    root = PROJECT_ROOT / DATA_ROOT
    paths = (
        sorted(
            (
                p
                for p in root.rglob("*.json")
                if not any(part.startswith(".") for part in p.relative_to(root).parts)
            ),
            reverse=True,
        )
        if root.exists()
        else []
    )
    dataset, selected = None, None
    if paths:
        options = {str(path): path for path in paths}
        if st.session_state.get("spatial_dataset") not in options:
            st.session_state.pop("spatial_dataset", None)
        selected = options[
            st.selectbox(
                "Dataset met symboolparen",
                list(options),
                format_func=lambda value: str(options[value].relative_to(root)),
                key="spatial_dataset",
            )
        ]
        try:
            dataset = read_dataset(selected.read_bytes())
        except (OSError, ValueError, TypeError) as error:
            st.error(f"Dataset kan niet worden gebruikt: {error}")
        else:
            st.dataframe(
                [
                    {"Split": split, **counts}
                    for split, counts in dataset["counts"].items()
                ],
                hide_index=True,
            )
            if dataset["metadata"].get("label_origin"):
                st.info(
                    "Deze dataset bevat synthetische boxvariaties. De varianten zijn geen onafhankelijke nieuwe waarnemingen."
                )
                st.caption("Labelbron: " + str(dataset["metadata"]["label_origin"]))
                if dataset["metadata"].get("source_images") == 1:
                    st.caption(
                        "Alle voorbeelden komen van één foto. Validatie is gescheiden per formule, niet per foto."
                    )
                with st.expander("Herkomst en augmentatie-instellingen"):
                    st.json(dataset["metadata"])
            if not dataset["has_expression_ids"]:
                st.caption(
                    "Geen expression_id aanwezig: overlap van expressies tussen splits kan niet worden gecontroleerd."
                )
            if any(value == 0 for value in dataset["counts"]["val"].values()):
                st.warning(
                    "Niet alle relaties komen voor in validatie. Macro-F1 telt ontbrekende klassen als 0; balanced accuracy gebruikt aanwezige klassen."
                )
            raw_dataset = json.loads(selected.read_text(encoding="utf-8"))
            preview_split = st.selectbox(
                "Split voor bbox-preview", ["train", "val"], key="spatial_bbox_split"
            )
            preview_rows = raw_dataset.get(preview_split, [])
            if preview_rows:
                preview_index = st.selectbox(
                    "Synthetisch symboolpaar",
                    range(len(preview_rows)),
                    format_func=lambda i: (
                        f"Paar {i + 1} · {preview_rows[i].get('expression_id', 'zonder expression_id')} · {preview_rows[i]['label']}"
                    ),
                    key="spatial_bbox_pair",
                )
                preview_row = preview_rows[preview_index]
                fig, axis = plt.subplots(figsize=(7, 3.2))
                for box, color, label in (
                    (preview_row["source_box"], "#2878b5", "Bronbox"),
                    (preview_row["target_box"], "#e1812c", "Doelbox"),
                ):
                    x1, y1, x2, y2 = box
                    axis.add_patch(
                        Rectangle(
                            (x1, y1),
                            x2 - x1,
                            y2 - y1,
                            fill=False,
                            linewidth=2.5,
                            edgecolor=color,
                            label=label,
                        )
                    )
                x1, y1, x2, y2 = preview_row["source_box"]
                a1, b1, a2, b2 = preview_row["target_box"]
                axis.set_xlim(min(x1, a1) - 10, max(x2, a2) + 10)
                axis.set_ylim(max(y2, b2) + 10, min(y1, b1) - 10)
                axis.set_aspect("equal", adjustable="box")
                axis.legend()
                axis.grid(alpha=0.2)
                st.pyplot(fig)
                plt.close(fig)
                st.caption(
                    "Synthetische bbox-preview: blauw = bron, oranje = doel. De getekende uitsnede toont alleen geometrie, geen bronafbeelding."
                )
    else:
        st.info(
            "Nog geen relatiedataset beschikbaar. Upload een gelabelde dataset om training mogelijk te maken."
        )

    return dataset, selected


def render_training_form(dataset, selected):
    """Start an isolated MLP run using the validated dataset selection."""
    with st.form("spatial_training_form"):
        columns = st.columns(4)
        epochs = columns[0].number_input(
            "Max epochs", 1, 1000, 25, key="spatial_epochs"
        )
        batch = columns[1].number_input(
            "Batchgrootte", 1, 4096, 32, key="spatial_batch"
        )
        seed = columns[2].number_input("Seed", 0, 2**31 - 1, 42, key="spatial_seed")
        rate = columns[3].number_input(
            "Learning rate", 0.000001, 0.1, 0.001, format="%.6f", key="spatial_rate"
        )
        st.caption(
            "Adam · sparse categorical cross-entropy · stoppen na 5 epochs zonder verbetering in val_loss; beste gewichten herstellen."
        )
        submitted = st.form_submit_button(
            "Start MLP-training", disabled=dataset is None, type="primary"
        )
    if submitted and selected is not None:
        try:
            run = start_training(
                selected,
                epochs=int(epochs),
                batch_size=int(batch),
                seed=int(seed),
                learning_rate=float(rate),
            )
        except (OSError, ValueError) as error:
            st.error(f"Training starten mislukt: {error}")
        else:
            st.success(f"Training gestart: {run.name}")


def render_runs():
    """Show the selected run; return false when there are no runs to inspect."""
    st.subheader("MLP-trainingsruns")
    st.button("Voortgang vernieuwen", key="spatial_refresh")
    runs = sorted(RUNS_ROOT.glob("*/status.json"), reverse=True)
    if not runs:
        st.info("Er zijn nog geen MLP-trainingsruns.")
        return False
    run_path = st.selectbox(
        "Run bekijken",
        runs,
        format_func=lambda path: path.parent.name,
        key="spatial_run",
    )
    status = _read(run_path)
    current, maximum = (
        int(status.get("current_epoch", 0)),
        max(1, int(status.get("epochs", 1))),
    )
    st.progress(
        1.0 if status.get("state") == "completed" else min(current / maximum, 1.0),
        text=f"{status.get('state', 'onbekend')} · epoch {current}/{maximum}",
    )
    st.caption(
        f"Run: {run_path.parent.name} · seed {status.get('seed')} · learning rate {status.get('learning_rate')}"
    )
    if status.get("error"):
        st.error(status["error"])
    history = _read(run_path.parent / "history.json").get("epochs", [])
    if history:
        st.line_chart(history, x="epoch", y=["loss", "val_loss"])
    evaluation = _read(run_path.parent / "evaluation.json")
    if evaluation:
        for column, metric in zip(
            st.columns(3), ("accuracy", "macro_f1", "balanced_accuracy")
        ):
            column.metric(metric, f"{evaluation[metric]:.1%}")
        st.dataframe(evaluation["per_class"], hide_index=True)
        st.subheader("Confusion matrix")
        normalized = st.toggle(
            "Normaliseer per werkelijke relatie",
            value=True,
            key="spatial_confusion_normalized",
        )
        st.pyplot(confusion_figure(evaluation["confusion"], normalized))
        st.caption(
            "Validatie van de geselecteerde run. Rijen = werkelijk; kolommen = voorspeld. Een lege rij bevat geen validatievoorbeelden."
        )
        st.caption(f"Model: {run_path.parent / 'final.keras'} (met final.schema.json)")
    log = run_path.parent / "training.log"
    if log.exists():
        with st.expander("Trainingslog"):
            st.code(
                "\n".join(
                    log.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
                )
            )

    return True


def render_errors():
    """Inspect validation errors for the run selected in the training-runs tab."""
    st.subheader("Foutieve validatievoorspellingen")
    selected_run = st.session_state.get("spatial_run")
    run_path = Path(selected_run) if selected_run else None
    if (
        run_path is None
        or not run_path.is_file()
        or run_path.parent.parent != RUNS_ROOT
    ):
        st.info("Kies eerst een run in de tab Training runs.")
    elif not (run_path.parent / "final.keras").is_file():
        st.info("Deze run heeft nog geen opgeslagen eindmodel.")
    else:
        metadata = _read(run_path.parent / "metadata.json")
        snapshot = Path(metadata.get("snapshot_path", ""))
        if not snapshot.is_file() or not snapshot.resolve().is_relative_to(
            (PROJECT_ROOT / DATA_ROOT / ".snapshots").resolve()
        ):
            st.error(
                "De bewaarde validatiedataset van deze run ontbreekt of is ongeldig."
            )
        else:
            document = json.loads(snapshot.read_text(encoding="utf-8"))
            rows = document.get("val", [])
            if not rows:
                st.info("Geen validatieparen in deze run.")
            else:
                from keras.models import load_model

                from .features import extract_features

                model = load_model(run_path.parent / "final.keras", compile=False)
                features = extract_features(
                    [row["source_box"] for row in rows],
                    [row["target_box"] for row in rows],
                )
                probabilities = np.asarray(model.predict(features, verbose=0))
                names = ("RIGHT", "SUPERSCRIPT", "NONE")
                expression_boxes = {}
                for row in rows:
                    expression_id = row.get("expression_id")
                    if (
                        expression_id is None
                        or "source_id" not in row
                        or "target_id" not in row
                    ):
                        continue
                    boxes = expression_boxes.setdefault(expression_id, {})
                    boxes.setdefault(str(row["source_id"]), row["source_box"])
                    boxes.setdefault(str(row["target_id"]), row["target_box"])
                errors = []
                for index, (row, scores) in enumerate(
                    zip(rows, probabilities, strict=True)
                ):
                    actual = (
                        names[row["label"]]
                        if isinstance(row["label"], int)
                        else row["label"]
                    )
                    predicted = names[int(np.argmax(scores))]
                    if actual != predicted:
                        errors.append(
                            {
                                "index": index,
                                "expression": row.get("expression_id", "—"),
                                "werkelijk": actual,
                                "voorspeld": predicted,
                                "confidence": float(np.max(scores)),
                                "source_id": str(row.get("source_id", "bron")),
                                "target_id": str(row.get("target_id", "doel")),
                                "context_boxes": expression_boxes.get(
                                    row.get("expression_id"), {}
                                ),
                                "source_box": row["source_box"],
                                "target_box": row["target_box"],
                            }
                        )
                if not errors:
                    st.success(
                        "Geen foutieve voorspellingen op de validatieset van deze run."
                    )
                else:
                    st.caption(
                        f"{len(errors)} fout(en) van {len(rows)} validatieparen · run {run_path.parent.name}"
                    )
                    st.dataframe(
                        [
                            {
                                k: v
                                for k, v in error.items()
                                if k
                                not in {
                                    "index",
                                    "source_box",
                                    "target_box",
                                    "context_boxes",
                                }
                            }
                            for error in errors
                        ],
                        hide_index=True,
                    )
                    chosen = st.selectbox(
                        "Fout bekijken",
                        range(len(errors)),
                        format_func=lambda i: (
                            f"{i + 1}: {errors[i]['expression']} · {errors[i]['werkelijk']} → {errors[i]['voorspeld']}"
                        ),
                        key="spatial_error_example",
                    )
                    error = errors[chosen]
                    fig, axis = plt.subplots(figsize=(7, 3))
                    all_boxes = error["context_boxes"] or {
                        error["source_id"]: error["source_box"],
                        error["target_id"]: error["target_box"],
                    }
                    for box_id, box in all_boxes.items():
                        if box_id == error["source_id"]:
                            color, label = "#2878b5", "Bron"
                        elif box_id == error["target_id"]:
                            color, label = "#d94a4a", "Doel"
                        else:
                            color, label = "#777777", "Overige formuleboxen"
                        x1, y1, x2, y2 = box
                        axis.add_patch(
                            Rectangle(
                                (x1, y1),
                                x2 - x1,
                                y2 - y1,
                                fill=False,
                                linewidth=2.5
                                if label != "Overige formuleboxen"
                                else 1.5,
                                edgecolor=color,
                                label=label,
                            )
                        )
                        axis.text(
                            x1,
                            y1 - 4,
                            box_id,
                            color=color,
                            fontsize=8,
                            ha="left",
                            va="bottom",
                        )
                    coordinates = np.asarray(list(all_boxes.values()), dtype=float)
                    pad = (
                        max(
                            float(np.ptp(coordinates[:, [0, 2]])),
                            float(np.ptp(coordinates[:, [1, 3]])),
                            20,
                        )
                        * 0.08
                    )
                    axis.set_xlim(
                        coordinates[:, 0].min() - pad, coordinates[:, 2].max() + pad
                    )
                    axis.set_ylim(
                        coordinates[:, 3].max() + pad, coordinates[:, 1].min() - pad
                    )
                    axis.set_aspect("equal", adjustable="box")
                    axis.set_title(
                        f"Werkelijk: {error['werkelijk']} · Voorspeld: {error['voorspeld']} ({error['confidence']:.1%})"
                    )
                    axis.legend()
                    axis.grid(alpha=0.2)
                    st.pyplot(fig)
                    plt.close(fig)
                    st.caption(
                        f"Formule {error['expression']} · bronbox {error['source_id']} → doelbox {error['target_id']} · overige box-ID's zijn grijs."
                    )


def render_training() -> None:
    st.header("Spatial relations trainen")
    st.caption(
        "MLP: 8 geometrische features → 64 → 32 → Dropout 0,2 → RIGHT / SUPERSCRIPT / NONE."
    )
    st.write(
        "Kies een dataset met gelabelde symboolparen. Iedere training krijgt een eigen run met model, voortgang en evaluatie."
    )
    dataset_tab, training_tab, runs_tab, errors_tab = st.tabs(
        ["Dataset", "Model trainen", "Training runs", "Fouten"]
    )
    with dataset_tab:
        dataset, selected = render_dataset()
    with training_tab:
        render_training_form(dataset, selected)
    with runs_tab:
        if not render_runs():
            return
    with errors_tab:
        render_errors()
