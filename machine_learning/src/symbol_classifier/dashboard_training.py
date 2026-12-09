"""Training controls and views of saved learning-curve experiments."""

import streamlit as st

from symbol_classifier import MODEL_BUILDERS, MODEL_LABELS
from symbol_classifier.dashboard_analysis import (
    latest_learning_curve_results,
    learning_curve_figure,
    learning_curve_summary,
    read_learning_curve,
)
from symbol_classifier.dashboard_runtime import (
    delete_model_runs,
    model_training_statuses,
    read_json,
    start_training_process,
    stop_training_process,
    training_status_rows,
)
from symbol_classifier.dataset_versions import (
    available_training_datasets,
    dataset_details,
    dataset_version_label,
)


def render_model_training(trained_models):
    """Configure isolated runs and expose existing stop and delete controls."""
    st.subheader("Nieuw model trainen")
    st.write(
        "Iedere training krijgt een eigen runmap. Na voltooiing kun je het model "
        "bovenaan selecteren voor resultaten en inference."
    )
    training_datasets = available_training_datasets()
    if not training_datasets:
        st.warning("Geen complete trainingsdataset gevonden.")
        return False
    training_dataset_version = st.selectbox(
        "Dataset voor training",
        tuple(training_datasets),
        format_func=dataset_version_label,
        key="training_dataset_version",
    )
    training_data_dir = training_datasets[training_dataset_version]
    training_dataset_details = dataset_details(training_data_dir)
    st.caption(
        f"{sum(training_dataset_details['counts']['train'].values())} training · "
        f"{sum(training_dataset_details['counts']['val'].values())} validatie · "
        f"{training_data_dir}"
    )
    st.caption(
        "De datasetkeuze geldt voor deze training en de bijbehorende validatie tijdens training."
    )
    with st.form("model_training_form"):
        training_model_name = st.selectbox(
            "Modelfunctie",
            tuple(MODEL_BUILDERS),
            format_func=lambda name: MODEL_LABELS[name],
        )
        training_columns = st.columns(4)
        epochs = training_columns[0].number_input(
            "Max epochs", min_value=1, max_value=200, value=25, step=1
        )
        seed = training_columns[1].number_input(
            "Seed", min_value=0, max_value=2_147_483_647, value=42, step=1
        )
        batch_size = training_columns[2].number_input(
            "Batchgrootte", min_value=1, max_value=256, value=32, step=1
        )
        learning_rate = training_columns[3].number_input(
            "Learning rate",
            min_value=0.000001,
            max_value=0.1,
            value=0.001,
            step=0.0001,
            format="%.6f",
        )
        start_training = st.form_submit_button("Start training", type="primary")

    if start_training:
        run_dir, process_id = start_training_process(
            training_model_name,
            int(epochs),
            int(seed),
            int(batch_size),
            float(learning_rate),
            data_dir=training_data_dir,
            dataset_version=training_dataset_version,
        )
        st.success(f"Training gestart als proces {process_id}. Run: {run_dir}")

    st.button("Status vernieuwen")
    statuses = model_training_statuses()
    if statuses:
        st.dataframe(
            training_status_rows(statuses),
            hide_index=True,
            width="stretch",
            column_config={
                "Val accuracy": st.column_config.NumberColumn(format="percent"),
                "Macro-F1": st.column_config.NumberColumn(format="percent"),
            },
        )
        latest_status_path, latest_status = statuses[0]
        maximum_epochs = max(1, int(latest_status.get("epochs", 1)))
        current_epoch = min(int(latest_status.get("current_epoch", 0)), maximum_epochs)
        progress_value = (
            1.0
            if latest_status.get("state") == "completed"
            else current_epoch / maximum_epochs
        )
        st.progress(
            progress_value,
            text=(
                f"Laatste run: {latest_status.get('model_label', '?')} — "
                f"{latest_status.get('state', 'unknown')} — "
                f"epoch {current_epoch}/{maximum_epochs}"
            ),
        )
        log_path = (
            latest_status_path.parent.parent / f"{latest_status_path.parent.name}.log"
        )
        if log_path.is_file():
            try:
                log_lines = log_path.read_text(
                    encoding="utf-8", errors="replace"
                ).splitlines()
                with st.expander("Laatste trainingslog"):
                    st.code("\n".join(log_lines[-30:]))
            except OSError:
                st.caption("De trainingslog wordt momenteel bijgewerkt.")
    else:
        st.info("Er zijn nog geen modeltrainingen vanuit het dashboard gestart.")

    active_statuses = [
        (status_path, status)
        for status_path, status in statuses
        if status.get("state") in {"starting", "running"}
        and isinstance(status.get("process_id"), int)
    ]
    if active_statuses:
        st.divider()
        st.subheader("Actieve training stoppen")
        active_status_path = st.selectbox(
            "Actieve run",
            tuple(status_path for status_path, _ in active_statuses),
            format_func=lambda path: (
                f"{read_json(path).get('model_label', '?')} — "
                f"{read_json(path).get('run_id', path.parent.name)}"
            ),
            key="training_run_to_stop",
        )
        active_status = read_json(active_status_path)
        st.caption(
            "De training wordt direct beëindigd. Reeds geschreven checkpoints, "
            "trainingshistorie en logs blijven in de runmap staan."
        )
        confirm_stop = st.checkbox(
            f"Stop run {active_status.get('run_id', active_status_path.parent.name)}",
            key="confirm_training_stop",
        )
        if st.button(
            "Stop training",
            type="primary",
            disabled=not confirm_stop,
        ):
            stopped_status = stop_training_process(active_status_path)
            st.session_state["training_stopped_message"] = (
                f"Training gestopt: {stopped_status.get('run_id', active_status_path.parent.name)}"
            )
            st.rerun()

    st.divider()
    st.subheader("Getrainde modelrun verwijderen")
    deletable_models = {
        key: model for key, model in trained_models.items() if key != "baseline"
    }
    if deletable_models:
        deletion_keys = st.multiselect(
            "Modelruns",
            tuple(deletable_models),
            format_func=lambda key: deletable_models[key]["label"],
            key="model_runs_to_delete",
        )
        st.caption(
            "Hiermee verwijder je de opgeslagen weights, metrics, historie en "
            "TensorBoard-data van de geselecteerde runs. De architectuurcode blijft bestaan."
        )
        confirm_deletion = st.checkbox(
            f"Verwijder {len(deletion_keys)} geselecteerde modelrun(s) definitief",
            disabled=not deletion_keys,
        )
        if st.button(
            "Verwijder geselecteerde modelruns",
            type="primary",
            disabled=not deletion_keys or not confirm_deletion,
        ):
            deleted_runs = delete_model_runs(
                [deletable_models[key] for key in deletion_keys]
            )
            st.cache_data.clear()
            st.cache_resource.clear()
            st.session_state["model_deleted_message"] = (
                f"{len(deleted_runs)} modelrun(s) verwijderd: "
                + ", ".join(path.name for path in deleted_runs)
            )
            st.rerun()
    else:
        st.info(
            "Er zijn nog geen verwijderbare dashboardruns. "
            "De bestaande baseline blijft beschermd."
        )

    return True


def render_learning_curve():
    """Show saved learning-curve experiments without starting training."""
    st.subheader("Trainingsdata tegenover validatieprestaties")
    results_path = latest_learning_curve_results()
    st.code(
        "python -m symbol_classifier.experiments.learning_curve",
        language="powershell",
    )
    if results_path:
        learning_rows = read_learning_curve(results_path)
        st.caption(
            f"Laatste experiment: {results_path.parent.name} — "
            f"{len(learning_rows)} voltooide runs"
        )
        metric_options = {
            "Accuracy": "accuracy",
            "Balanced accuracy": "balanced_accuracy",
            "Macro-F1": "macro_f1",
            "Macro-precision": "macro_precision",
            "Validatieloss": "validation_loss",
        }
        selected_metric_label = st.selectbox("Metric", tuple(metric_options))
        selected_metric = metric_options[selected_metric_label]
        st.pyplot(
            learning_curve_figure(
                learning_rows,
                selected_metric,
                selected_metric_label,
            ),
            width="content",
        )
        st.dataframe(
            learning_curve_summary(learning_rows),
            hide_index=True,
            width="stretch",
            column_config={
                "Trainingsdeel": st.column_config.NumberColumn(format="percent"),
                "Gemiddelde accuracy": st.column_config.NumberColumn(format="percent"),
                "Spreiding accuracy": st.column_config.NumberColumn(format="percent"),
                "Gemiddelde balanced accuracy": st.column_config.NumberColumn(
                    format="percent"
                ),
                "Gemiddelde macro-F1": st.column_config.NumberColumn(format="percent"),
            },
        )
        st.caption(
            "De lijn toont het gemiddelde van de seeds per hoeveelheid data. "
            "De foutbalken tonen één standaardafwijking."
        )
    else:
        st.info(
            "Er zijn nog geen resultaten. Voer eerst het bovenstaande commando uit. "
            "Met --dry-run kun je de subsets controleren zonder modellen te trainen."
        )
