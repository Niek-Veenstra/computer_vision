"""Streamlit controls for supplied relation datasets and isolated MLP runs."""

from datetime import datetime
import json

import streamlit as st

from .dataset import DATA_ROOT, read_dataset
from .model_training import PROJECT_ROOT, RUNS_ROOT, start_training
from .plots import confusion_figure


def _read(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def render_training() -> None:
    st.header('Spatial relations trainen')
    st.caption('MLP: 8 geometrische features → 64 → 32 → Dropout 0,2 → RIGHT / SUPERSCRIPT / NONE.')
    st.write('Kies een dataset met gelabelde symboolparen. Iedere training krijgt een eigen run met model, voortgang en evaluatie.')
    dataset_tab, training_tab, runs_tab = st.tabs(['Dataset', 'Model trainen', 'Training runs'])
    with dataset_tab:
        with st.expander('Datasetformaat'):
            st.markdown(
                'Gebruik een JSON-object met `schema_version: 1` en twee lijsten: `train` en `val`. '
                'Elk paar bevat `source_box` en `target_box` (elk vier xyxy-getallen), en `label` '
                '(`RIGHT`, `SUPERSCRIPT` of `NONE`; ook indices 0, 1, 2 zijn toegestaan). '
                'Optioneel: `expression_id` op ieder paar. Dezelfde expressie mag niet in beide splits staan. '
                'Alle drie relaties zijn vereist in training. Splits worden behouden.'
            )
            st.caption('Plaats bestanden onder ml_data/spatial_relations/ of upload hieronder je gelabelde JSON. Er worden geen trainingsvoorbeelden gegenereerd.')
        uploaded = st.file_uploader('Relatiedataset uploaden', type=['json'], key='spatial_upload')
        if uploaded is not None:
            try:
                read_dataset(uploaded.getvalue())
            except (ValueError, TypeError) as error:
                st.error(f'Ongeldige dataset: {error}')
            else:
                if st.button('Bewaar relatiedataset', key='spatial_save_upload'):
                    root = PROJECT_ROOT / DATA_ROOT
                    root.mkdir(parents=True, exist_ok=True)
                    path = root / (datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.json')
                    with path.open('xb') as file:
                        file.write(uploaded.getvalue())
                    st.session_state['spatial_dataset'] = str(path)
                    st.success('Relatiedataset opgeslagen.')
        root = PROJECT_ROOT / DATA_ROOT
        paths = sorted((p for p in root.rglob('*.json') if not any(part.startswith('.') for part in p.relative_to(root).parts)), reverse=True) if root.exists() else []
        dataset, selected = None, None
        if paths:
            options = {str(path): path for path in paths}
            if st.session_state.get('spatial_dataset') not in options:
                st.session_state.pop('spatial_dataset', None)
            selected = options[st.selectbox('Dataset met symboolparen', list(options),
                                            format_func=lambda value: str(options[value].relative_to(root)), key='spatial_dataset')]
            try:
                dataset = read_dataset(selected.read_bytes())
            except (OSError, ValueError, TypeError) as error:
                st.error(f'Dataset kan niet worden gebruikt: {error}')
            else:
                st.dataframe([{'Split': split, **counts} for split, counts in dataset['counts'].items()], hide_index=True)
                if dataset['metadata'].get('label_origin'):
                    st.info('Deze dataset bevat synthetische boxvariaties. De varianten zijn geen onafhankelijke nieuwe waarnemingen.')
                    st.caption('Labelbron: ' + str(dataset['metadata']['label_origin']))
                    if dataset['metadata'].get('source_images') == 1:
                        st.caption('Alle voorbeelden komen van één foto. Validatie is gescheiden per formule, niet per foto.')
                    with st.expander('Herkomst en augmentatie-instellingen'):
                        st.json(dataset['metadata'])
                if not dataset['has_expression_ids']:
                    st.caption('Geen expression_id aanwezig: overlap van expressies tussen splits kan niet worden gecontroleerd.')
                if any(value == 0 for value in dataset['counts']['val'].values()):
                    st.warning('Niet alle relaties komen voor in validatie. Macro-F1 telt ontbrekende klassen als 0; balanced accuracy gebruikt aanwezige klassen.')
        else:
            st.info('Nog geen relatiedataset beschikbaar. Upload een gelabelde dataset om training mogelijk te maken.')
    with training_tab:
        with st.form('spatial_training_form'):
            columns = st.columns(4)
            epochs = columns[0].number_input('Max epochs', 1, 1000, 25, key='spatial_epochs')
            batch = columns[1].number_input('Batchgrootte', 1, 4096, 32, key='spatial_batch')
            seed = columns[2].number_input('Seed', 0, 2**31 - 1, 42, key='spatial_seed')
            rate = columns[3].number_input('Learning rate', 0.000001, 0.1, 0.001, format='%.6f', key='spatial_rate')
            st.caption('Adam · sparse categorical cross-entropy · stoppen na 5 epochs zonder verbetering in val_loss; beste gewichten herstellen.')
            submitted = st.form_submit_button('Start MLP-training', disabled=dataset is None, type='primary')
        if submitted and selected is not None:
            try:
                run = start_training(selected, epochs=int(epochs), batch_size=int(batch), seed=int(seed), learning_rate=float(rate))
            except (OSError, ValueError) as error:
                st.error(f'Training starten mislukt: {error}')
            else:
                st.success(f'Training gestart: {run.name}')
    with runs_tab:
        st.subheader('MLP-trainingsruns')
        st.button('Voortgang vernieuwen', key='spatial_refresh')
        runs = sorted(RUNS_ROOT.glob('*/status.json'), reverse=True)
        if not runs:
            st.info('Er zijn nog geen MLP-trainingsruns.')
            return
        run_path = st.selectbox('Run bekijken', runs, format_func=lambda path: path.parent.name, key='spatial_run')
        status = _read(run_path)
        current, maximum = int(status.get('current_epoch', 0)), max(1, int(status.get('epochs', 1)))
        st.progress(1.0 if status.get('state') == 'completed' else min(current / maximum, 1.0),
                    text=f"{status.get('state', 'onbekend')} · epoch {current}/{maximum}")
        st.caption(f"Run: {run_path.parent.name} · seed {status.get('seed')} · learning rate {status.get('learning_rate')}")
        if status.get('error'):
            st.error(status['error'])
        history = _read(run_path.parent / 'history.json').get('epochs', [])
        if history:
            st.line_chart(history, x='epoch', y=['loss', 'val_loss'])
        evaluation = _read(run_path.parent / 'evaluation.json')
        if evaluation:
            for column, metric in zip(st.columns(3), ('accuracy', 'macro_f1', 'balanced_accuracy')):
                column.metric(metric, f'{evaluation[metric]:.1%}')
            st.dataframe(evaluation['per_class'], hide_index=True)
            st.subheader('Confusion matrix')
            normalized = st.toggle('Normaliseer per werkelijke relatie', value=True, key='spatial_confusion_normalized')
            st.pyplot(confusion_figure(evaluation['confusion'], normalized))
            st.caption('Validatie van de geselecteerde run. Rijen = werkelijk; kolommen = voorspeld. Een lege rij bevat geen validatievoorbeelden.')
            st.caption(f"Model: {run_path.parent / 'final.keras'} (met final.schema.json)")
        log = run_path.parent / 'training.log'
        if log.exists():
            with st.expander('Trainingslog'):
                st.code('\n'.join(log.read_text(encoding='utf-8', errors='replace').splitlines()[-40:]))
