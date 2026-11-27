"""Streamlit controls for paired geometric robustness experiments."""

from pathlib import Path
import hashlib
import json

import matplotlib.pyplot as plt
from PIL import Image
import streamlit as st

from symbol_classifier.experiments.robustness import (
    classifier_input, detector_architecture, detector_samples, evaluate_classifier, evaluate_detector,
    read_classifier_samples, scenarios, transform, write_report,
)


KINDS = {
    "rotation": "Rotatie (graden)", "perspective_x": "Perspectief links/rechts (fractie)",
    "perspective_y": "Perspectief boven/onder (fractie)", "scale": "Schaalfactor",
    "translate_x": "Horizontale verplaatsing (fractie)",
    "translate_y": "Verticale verplaatsing (fractie)", "shear": "Shear (graden)",
}


def render_robustness(selected_classifier, class_names, symbols, detector_models, classifier_loader, detector_loader, data_dir):
    st.subheader("Gevoeligheid voor rotatie en camerahoeken")
    st.write("Vergelijk hetzelfde validatiebeeld met het origineel, zonder opnieuw te trainen. "
             "Elke proef verandert één geometrische factor. De bronbestanden blijven intact.")
    st.caption("Perspectiefwaarden zijn vervormingssterktes, geen gemeten camerahoeken. "
               "Het canvas wordt zo nodig groter om afsnijden te vermijden. Dat kan bij de "
               "modelresize ook de effectieve schaal veranderen. Licht en onscherpte worden hier niet gevarieerd.")
    mode = st.radio("Wat wil je testen?", ["CNN — symbool raden", "YOLO — bounding boxes vinden"], horizontal=True)
    classifier_mode = mode.startswith("CNN")
    selected_detector = None
    if classifier_mode:
        if selected_classifier is None:
            st.info("Selecteer eerst een getraind CNN-model bovenaan het dashboard.")
            return
        model_path = Path(selected_classifier["path"])
        identity = {"architecture": selected_classifier["model_name"], "run": selected_classifier["run_id"]}
        directory = data_dir / "val"
        samples = read_classifier_samples(directory, class_names)
    else:
        if not detector_models:
            st.info("Er zijn geen lokale YOLO-checkpoints beschikbaar.")
            return
        selected_detector = st.selectbox("YOLO-run voor hoekexperiment", list(detector_models), key="robust_detector")
        model_path = Path(detector_models[selected_detector])
        identity = {"architecture": "YOLO — checkpoint", "run": selected_detector}
        directory = Path("ml_data/dataset_yolo/images/val")
        samples = detector_samples(directory)
        st.caption("Dit meet boxdetectie bij een vaste confidence en IoU-drempel; geen mAP of segmentatiemaskers.")
    st.write(f"Model: **{identity['architecture']}** · run: **{identity['run']}**")
    kinds = st.multiselect("Vervormingen", list(KINDS),
                           default=["rotation", "perspective_x", "perspective_y"],
                           format_func=KINDS.get, key="robust_kinds")
    if not kinds:
        st.info("Kies minimaal één vervorming.")
        return
    cases = scenarios(kinds)
    confidence, iou, image_size = .25, .5, 640
    if not classifier_mode:
        columns = st.columns(3)
        confidence = columns[0].slider("Detectie confidence", .05, .95, .25, .05, key="robust_conf")
        iou = columns[1].slider("Match-IoU", .1, .9, .5, .05, key="robust_iou")
        image_size = columns[2].selectbox("YOLO-beeldmaat", [640, 960, 1280], key="robust_size")
    sample_path = st.selectbox("Voorbeeldbeeld", [str(path) for path, _ in samples],
                              format_func=lambda value: str(Path(value).relative_to(directory)), key="robust_sample")
    case_name = st.selectbox("Voorbeeldvervorming", [case.name for case in cases], key="robust_case")
    case = next(case for case in cases if case.name == case_name)
    with Image.open(sample_path) as source:
        original = source.convert("RGB")
    altered, _ = transform(original, case)
    columns = st.columns(2)
    columns[0].image(original, caption="Origineel", width=320)
    columns[1].image(altered, caption=case.name, width=320)
    if st.button("Voorspelling van dit voorbeeld vergelijken", key="robust_preview"):
        if classifier_mode:
            import numpy as np
            model = classifier_loader(str(model_path), model_path.stat().st_mtime_ns)
            scores = np.asarray(model.predict(np.stack([classifier_input(original), classifier_input(altered)]), verbose=0))
            actual = dict((str(path), label) for path, label in samples)[sample_path]
            st.write(f"Werkelijk symbool: **{symbol(class_names[actual], symbols)}**")
            for column, probabilities in zip(columns, scores):
                column.dataframe([{"Voorspelling": symbol(class_names[index], symbols),
                                   "Confidence": float(probabilities[index])}
                                  for index in probabilities.argsort()[::-1][:3]], hide_index=True)
        else:
            model = detector_loader(str(model_path), model_path.stat().st_mtime_ns)
            for column, image in zip(columns, (original, altered)):
                result = model.predict(image, conf=confidence, imgsz=image_size, device="cpu", verbose=False)[0]
                column.image(Image.fromarray(result.plot()[..., ::-1]), caption="Gedetecteerde kaders", width=320)
    context = (
        mode, str(model_path), model_path.stat().st_mtime_ns,
        tuple((case.kind, case.value) for case in cases), confidence, iou, image_size,
        tuple((str(path), path.stat().st_mtime_ns, label.stat().st_mtime_ns if isinstance(label, Path) else label)
              for path, label in samples),
    )
    st.write(f"Volledige proef: **{len(samples)} validatiebeelden × {len(cases)} scenario's**.")
    st.caption("De validatiebeelden worden alleen tijdelijk vervormd voor deze gevoeligheidstest. "
               "Dit is geen nieuwe onafhankelijke testset en bewijst nog geen betere generalisatie.")
    if st.button("Volledig hoekexperiment uitvoeren", type="primary", key="run_robustness"):
        progress = st.progress(0.)
        try:
            if classifier_mode:
                model = classifier_loader(str(model_path), model_path.stat().st_mtime_ns)
                report = evaluate_classifier(model, samples, class_names, cases, progress.progress)
            else:
                model = detector_loader(str(model_path), model_path.stat().st_mtime_ns)
                report = evaluate_detector(model, samples, cases, confidence, iou, image_size, progress.progress)
                identity = {**identity, "architecture": detector_architecture(model)}
            output = write_report(report, model_path, identity, directory, samples)
            st.session_state["robustness_report"] = {"context": context, "report": report, "output": str(output)}
        except Exception as error:
            st.error(f"Experiment mislukt: {error}")
        finally:
            progress.empty()
    if st.button("Laatste overeenkomende rapport tonen", key="load_robustness_report"):
        loaded = None
        for report_path in sorted(Path("runs/robustness").glob("*/report.json"), reverse=True):
            candidate = json.loads(report_path.read_text(encoding="utf-8"))
            metadata = candidate.get("metadata", {})
            if candidate["mode"] != ("classifier" if classifier_mode else "detector"):
                continue
            if metadata.get("model") != str(model_path.resolve()):
                continue
            if candidate["scenarios"] != [{"kind": case.kind, "value": case.value} for case in cases]:
                continue
            if not classifier_mode and (candidate["confidence"], candidate["iou"], candidate["image_size"]) != (confidence, iou, image_size):
                continue
            if candidate["rows"][0]["samples"] != len(samples):
                continue
            if metadata["model_sha256"] != hashlib.sha256(model_path.read_bytes()).hexdigest():
                continue
            expected_paths = {str(path.resolve()) for path, label in samples}
            if not classifier_mode:
                expected_paths.update(str(label.resolve()) for _, label in samples)
            if {item["path"] for item in metadata["sources"]} != expected_paths:
                continue
            if not all(Path(item["path"]).is_file() and hashlib.sha256(Path(item["path"]).read_bytes()).hexdigest() == item["sha256"]
                       for item in metadata["sources"]):
                continue
            loaded = {"context": context, "report": candidate, "output": str(report_path.parent)}
            break
        if loaded:
            st.session_state["robustness_report"] = loaded
        else:
            st.info("Geen opgeslagen rapport met dezelfde modellen, bronbestanden en instellingen gevonden.")
    saved = st.session_state.get("robustness_report")
    if not saved or saved["context"] != context:
        if saved:
            st.info("De instellingen zijn veranderd. Voer het experiment opnieuw uit voor actuele resultaten.")
        return
    report, output = saved["report"], Path(saved["output"])
    st.success(f"Resultaten opgeslagen in {output}")
    st.caption(f"Rapportmodel: {report['metadata']['identity']}")
    metrics = ["accuracy", "balanced_accuracy", "macro_f1"] if classifier_mode else ["precision", "recall", "f1", "mean_matched_iou"]
    baseline = report["rows"][0]
    columns = st.columns(len(metrics))
    for column, metric in zip(columns, metrics):
        column.metric(f"Origineel: {metric}", f"{baseline[metric]:.1%}")
    st.dataframe(report["rows"], hide_index=True, width="stretch")
    for kind in kinds:
        rows = sorted((row for row in report["rows"] if row["kind"] == kind), key=lambda row: row["value"])
        neutral = 1 if kind == "scale" else 0
        rows = sorted([*rows, {**baseline, "value": neutral}], key=lambda row: row["value"])
        figure, axis = plt.subplots(figsize=(7, 2.8))
        for metric in metrics[:3]:
            axis.plot([r["value"] for r in rows], [r[metric] for r in rows], marker="o", label=metric)
        axis.set(xlabel=KINDS[kind], ylabel="Score", ylim=(0, 1.05))
        axis.legend()
        axis.grid(alpha=.2)
        st.pyplot(figure)
        plt.close(figure)
    chosen = st.selectbox("Resultaten van scenario", [row["scenario"] for row in report["rows"]], key="robust_result_case")
    if classifier_mode:
        per_class = report["details"][chosen]["per_class"]
        st.dataframe([{"Symbool": symbol(name, symbols), "Klasse": name, **item}
                      for name, item in zip(class_names, per_class)], hide_index=True)
        changed = [p for p in report["predictions"] if p["scenario"] == chosen and p["predicted"] != p["baseline_predicted"]]
        st.write(f"{len(changed)} voorspellingen veranderd tegenover het origineel.")
        for item in changed[:8]:
            case = next(case for case in cases if case.name == chosen)
            with Image.open(item["path"]) as source:
                image, _ = transform(source, case)
                pair = st.columns(2)
                pair[0].image(source.convert("RGB"), width=150,
                              caption=f"Origineel: {symbol(class_names[item['baseline_predicted']], symbols)}")
                pair[1].image(image, width=150,
                              caption=f"Vervormd: {symbol(class_names[item['predicted']], symbols)} · werkelijk {symbol(class_names[item['actual']], symbols)}")
    else:
        st.dataframe([{k: v for k, v in item.items() if k in {"path", "tp", "fp", "fn"}}
                      for item in report["predictions"] if item["scenario"] == chosen], hide_index=True)
    for filename in ("summary.csv", "predictions.csv", "report.json"):
        st.download_button(f"Download {filename}", (output / filename).read_bytes(),
                           file_name=filename, key=f"robust_download_{filename}")


def symbol(folder, symbols):
    index = int(folder.removeprefix("class_"))
    return symbols[index] if index < len(symbols) else folder
