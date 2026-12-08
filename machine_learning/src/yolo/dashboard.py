"""Dataset creation, training and run inspection for the symbol detector."""

import json
from pathlib import Path
import tempfile
import zipfile

from PIL import Image, ImageDraw
import streamlit as st

from dataset.util.augment_yolo_dataset import read_labels
from .dataset import ROOT, VERSIONS, build_dataset, inspect_dataset
from .model_training import RUNS, start_training


def read_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def render_yolo():
    st.header('YOLO-symbooldetectie')
    dataset_tab, training_tab, runs_tab = st.tabs(['Dataset', 'Model trainen', 'Training runs'])
    with dataset_tab:
        st.subheader('Detectiedataset maken')
        st.caption('Gebruik volledige bronafbeeldingen met bestaande annotaties. Alle symboolklassen worden samengevoegd tot één detectieklasse: symbol. De CNN bepaalt later welk symbool het is.')
        source_kind = st.radio('Bron', ['Bestaande dataset', 'YOLO-export uploaden'], horizontal=True, key='yolo_source_kind')
        source, upload = None, None
        if source_kind == 'Bestaande dataset':
            sources = sorted((p for p in (ROOT / 'ml_data/dataset_versions/symbols_and_operators').glob('*')
                              if (p / 'images').is_dir() and (p / 'labels').is_dir() and (p / 'classes.txt').is_file()), reverse=True)
            if sources:
                source = st.selectbox('Bronversie', sources, format_func=lambda p: p.name, key='yolo_source')
            else:
                st.info('Geen bronversies met annotaties gevonden; upload een YOLO-export.')
        else:
            upload = st.file_uploader('YOLO ZIP met images/, labels/ en classes.txt', type=['zip'], key='yolo_upload')
        left, right = st.columns(2)
        ratio = left.slider('Validatie (%)', 5, 50, 20, key='yolo_ratio')
        split_seed = right.number_input('Seed voor verdeling', 0, 2**31-1, 42, key='yolo_split_seed')
        st.caption('Splits op complete bronafbeeldingen, met minimaal één afbeelding per split. Identieke bestanden worden ontdubbeld. Een klein aantal bronpagina’s geeft weinig zekerheid over nieuwe foto’s.')
        if st.button('Maak YOLO-dataset', type='primary', disabled=source is None and upload is None):
            try:
                with st.spinner('Bronbeelden controleren en detectiedataset maken…'):
                    if upload is not None:
                        VERSIONS.mkdir(parents=True, exist_ok=True)
                        with tempfile.TemporaryDirectory(dir=VERSIONS, prefix='.upload-') as temporary:
                            archive = Path(temporary) / 'export.zip'
                            archive.write_bytes(upload.getvalue())
                            destination = build_dataset(archive, validation_ratio=ratio / 100, seed=int(split_seed))
                    else:
                        destination = build_dataset(source, validation_ratio=ratio / 100, seed=int(split_seed))
                st.session_state['yolo_dataset'] = str(destination)
                st.success(f'Dataset gemaakt: {destination.name}')
            except (OSError, ValueError, zipfile.BadZipFile) as error:
                st.error(f'Dataset maken mislukt: {error}')
        datasets = sorted((p.parent for p in VERSIONS.glob('*/dataset.yaml') if not p.parent.name.startswith('.')), reverse=True)
        selected, valid = None, False
        if datasets:
            options = {str(path): path for path in datasets}
            if st.session_state.get('yolo_dataset') not in options:
                st.session_state.pop('yolo_dataset', None)
            selected = options[st.selectbox('Detectiedataset', list(options), format_func=lambda s: options[s].name, key='yolo_dataset')]
            try:
                counts, _ = inspect_dataset(selected)
            except (OSError, ValueError, KeyError) as error:
                st.error(f'Dataset ongeldig: {error}')
            else:
                valid = True
                st.dataframe([{'Split': split, 'Afbeeldingen': count['images'], 'Boxes': count['boxes']} for split, count in counts.items()], hide_index=True)
                examples = sorted((selected / 'images').glob('*/*'))
                example = st.selectbox('Bronbeeld met detectieboxes', examples, format_func=lambda p: str(p.relative_to(selected / 'images')), key='yolo_preview')
                with Image.open(example) as opened:
                    preview = opened.convert('RGB')
                draw = ImageDraw.Draw(preview)
                for _, x, y, w, h in read_labels(selected / 'labels' / example.parent.name / (example.stem + '.txt'), 1):
                    draw.rectangle(((x-w/2)*preview.width, (y-h/2)*preview.height,
                                    (x+w/2)*preview.width, (y+h/2)*preview.height), outline='red', width=max(1, preview.width//600))
                st.image(preview, caption='Rood = geannoteerd symbool', width=700)
        else:
            st.info('Maak eerst een detectiedataset.')
    with training_tab:
        st.subheader('YOLO trainen')
        st.caption(f'Dataset: {selected.name if selected else "nog niet gekozen"}. Kies de dataset in de tab Dataset.')
        weights = []
        if (ROOT / 'yolo11n.pt').is_file():
            weights.append(ROOT / 'yolo11n.pt')
        weights.extend(sorted(RUNS.glob('*/weights/best.pt'), reverse=True))
        if not weights:
            st.info('Geen lokale startgewichten gevonden. Plaats yolo11n.pt in de projectmap.')
        with st.form('yolo_training'):
            initial = st.selectbox('Startgewichten', weights, format_func=lambda p: str(p.relative_to(ROOT))) if weights else None
            cols = st.columns(4)
            epochs = cols[0].number_input('Max epochs', 1, 1000, 100, key='yolo_epochs')
            batch = cols[1].number_input('Batchgrootte', 1, 128, 8, key='yolo_batch')
            size = cols[2].selectbox('Beeldgrootte', [320, 480, 640, 960, 1280], index=2, key='yolo_size')
            seed = cols[3].number_input('Seed', 0, 2**31-1, 42, key='yolo_seed')
            import torch
            devices = ['cpu', '0'] if torch.cuda.is_available() else ['cpu']
            device = st.selectbox('Apparaat', devices, format_func=lambda d: 'CPU' if d == 'cpu' else 'CUDA GPU 0', key='yolo_device')
            st.caption('Eigen runmap per training. Early stopping na 20 epochs zonder verbetering. Ultralytics-augmentaties worden tijdens training toegepast.')
            start = st.form_submit_button('Start YOLO-training', disabled=not valid or initial is None, type='primary')
        if start:
            try:
                run = start_training(selected, initial, epochs=int(epochs), batch_size=int(batch), image_size=int(size), seed=int(seed), device=device)
                st.success(f'Training gestart: {run.name}')
            except (OSError, ValueError) as error:
                st.error(f'Starten mislukt: {error}')
    with runs_tab:
        st.button('Status vernieuwen', key='yolo_refresh')
        paths = sorted(RUNS.glob('*/status.json'), reverse=True)
        if not paths:
            st.info('Nog geen YOLO-runs gestart via het dashboard.')
            return
        path = st.selectbox('Run', paths, format_func=lambda p: p.parent.name, key='yolo_run')
        status = read_json(path)
        epoch, epochs = status.get('current_epoch', 0), max(1, status.get('epochs', 1))
        st.progress(1.0 if status.get('state') == 'completed' else min(epoch / epochs, 1.0), text=f"{status.get('state')} · epoch {epoch}/{epochs}")
        if status.get('error'):
            st.error(status['error'])
        if status.get('metrics'):
            st.dataframe([{'Metric': key, 'Waarde': value} for key, value in status['metrics'].items()], hide_index=True)
        for name in ('results.png', 'confusion_matrix.png'):
            if (path.parent / name).is_file():
                st.image(str(path.parent / name))
        if (path.parent / 'weights/best.pt').exists():
            st.caption(f'Beste checkpoint: {path.parent / "weights/best.pt"}')
        log = path.parent / 'training.log'
        if log.exists():
            with st.expander('Trainingslog'):
                st.code('\n'.join(log.read_text(encoding='utf-8', errors='replace').splitlines()[-40:]))
