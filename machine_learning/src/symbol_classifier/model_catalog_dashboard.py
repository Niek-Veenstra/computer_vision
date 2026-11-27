"""Architecture lineage and recorded experiment results for the dashboard."""
import json
from pathlib import Path
from statistics import mean, stdev

import streamlit as st


def read_report(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def comparison_rows(report):
    return [dict(
        Architectuur=run['model'], Run=Path(run['run_dir']).name,
        Seed=run['seed'], Status=run['state'],
        **{label: run.get('metrics', {}).get(key) for label, key in
           [('Accuracy', 'accuracy'), ('Balanced accuracy', 'balanced_accuracy'), ('Macro-F1', 'macro_f1')]},
        **{'4 → 0': run.get('confusions_to_zero', {}).get('4'),
           '6 → 0': run.get('confusions_to_zero', {}).get('6')})
        for run in report.get('runs', [])]


def render_model_catalog():
    st.subheader('Modellen en modelmutaties')
    st.write('Een architectuur beschrijft de opbouw van het netwerk. Een modelrun is '
             'een afzonderlijke training daarvan, met een eigen dataset, seed en gewichten. '
             'Afgeleide varianten hebben een eigen naam en vervangen hun basismodel niet.')
    st.markdown('### CNN v1 en afgeleide varianten')
    st.write('De basis gebruikt drie convolutielagen (16, 32 en 32 filters), elk gevolgd '
             'door max pooling. Flatten bewaart de ruimtelijke indeling voor Dense(128). '
             'Alle v1-varianten gebruiken dezelfde rescaling, rotatie, zoom en dropout van 0,5.')
    st.dataframe([
        {'Architectuur': 'cnn_v1', 'Afgeleid van': 'Basis', 'Mutatie': 'Geen; referentie voor de vergelijking', 'Parameters': 1064975},
        {'Architectuur': 'cnn_v1_small_dense', 'Afgeleid van': 'cnn_v1', 'Mutatie': 'Dense(128) → Dense(32)', 'Parameters': 277007},
        {'Architectuur': 'cnn_v1_extra_pool', 'Afgeleid van': 'cnn_v1', 'Mutatie': 'Extra 2×2 max pooling vóór Flatten; raster 16×16 → 8×8', 'Parameters': 278543},
    ], hide_index=True, width='stretch')
    st.caption('Parameteraantallen gelden voor RGB-invoer van 128×128 en 15 klassen.')
    st.write('**Dense(32):** test of een kleinere beslislaag voldoende is en minder overfit. '
             '**Extra pooling:** test of grovere ruimtelijke kenmerken voldoende zijn, '
             'met ongeveer 74% minder parameters dan v1. Dit zijn hypotheses; de scores staan hieronder.')
    st.markdown('### CNN v2 en de variant zonder batch normalization')
    st.write('De oorspronkelijke v2-opzet gebruikt 32, 64, 128 en 256 filters, batch normalization '
             'en global average pooling. De historische run 20260923-113833-103317 voorspelde '
             'op de toenmalige validatieset steeds dezelfde klasse en geldt als mislukt.')
    st.info('De huidige builder cnn_v2 gebruikt inmiddels Flatten. Het oude label en de historische '
            'beschrijving noemen nog global pooling. Oude runs worden niet achteraf gewijzigd; '
            'vergelijk hun opgeslagen architectuur en dataset voordat je conclusies trekt.')
    st.dataframe([{'Architectuur': 'cnn_v2_gap_no_bn',
                   'Afgeleid van': 'Oorspronkelijke v2 met global pooling',
                   'Mutatie': 'Batch normalization verwijderd; bias-vrije convoluties behouden',
                   'Parameters': 422767}], hide_index=True, width='stretch')
    st.write('Deze variant behoudt global average pooling, Dense(128), dropout van 0,3 en geen '
             'augmentatie. Hij onderzoekt de verdenking op batch normalization. Een vergelijking '
             'met de oude mislukte run is geen zuivere test van die oorzaak: de dataset is veranderd.')

    st.markdown('### Architectuurvergelijkingen')
    reports = sorted(Path('runs/architecture_comparisons').glob('*/comparison.json'), reverse=True)
    if not reports:
        st.info('Er zijn nog geen vastgelegde architectuurvergelijkingen.')
        return
    selected = st.selectbox('Vergelijking', reports, format_func=lambda p: p.parent.name,
                            key='architecture_comparison_report')
    if st.button('Vergelijkingsresultaten vernieuwen', key='refresh_architecture_comparison'):
        st.rerun()
    report = read_report(selected)
    st.caption(f"Dataset: {report.get('dataset_version', 'onbekend')} · "
               f"Seeds: {report.get('seeds', [])} · Maximaal {report.get('epochs', '?')} epochs · "
               f"Batch: {report.get('batch_size', '?')} · Leersnelheid: {report.get('learning_rate', '?')}")
    runs = report.get('runs', [])
    completed = [run for run in runs if run.get('state') == 'completed']
    st.write(f'{len(completed)} runs afgerond. Alleen afgeronde runs hebben definitieve scores. '
             'De modelselector bovenaan blijft bepalen welk model de andere tabbladen tonen.')
    metric_columns = {name: st.column_config.NumberColumn(format='percent')
                      for name in ('Accuracy', 'Balanced accuracy', 'Macro-F1')}
    st.dataframe(comparison_rows(report), hide_index=True, width='stretch', column_config=metric_columns)
    summary = []
    for model in sorted({run['model'] for run in completed}):
        group = [run for run in completed if run['model'] == model]
        row = {'Architectuur': model, 'Afgeronde seeds': len(group)}
        for label, key in [('Accuracy', 'accuracy'), ('Balanced accuracy', 'balanced_accuracy'), ('Macro-F1', 'macro_f1')]:
            values = [run['metrics'][key] for run in group]
            row[label] = mean(values)
            if key == 'macro_f1':
                row['Spreiding macro-F1'] = stdev(values) if len(values) > 1 else None
        summary.append(row)
    if summary:
        st.markdown('**Gemiddelde per architectuur**')
        st.dataframe(summary, hide_index=True, width='stretch', column_config={
            **metric_columns, 'Spreiding macro-F1': st.column_config.NumberColumn(format='percent')})
        st.caption('Spreiding is de steekproefstandaardafwijking tussen seeds. Vergelijk gemiddelden pas '
                   'definitief wanneer alle architecturen dezelfde seeds hebben afgerond.')
        chosen = st.selectbox('Per-klasse-resultaten van run', completed,
                              format_func=lambda run: f"{run['model']} · {Path(run['run_dir']).name}",
                              key='architecture_class_run')
        metadata = read_report(Path(chosen['run_dir']) / 'metadata.json')
        symbols = metadata.get('class_symbols', [])
        rows = []
        for item in chosen['metrics'].get('per_class', []):
            index = int(item['class_name'].split('_')[-1])
            symbol = symbols[index] if index < len(symbols) else item['class_name']
            rows.append({'Symbool': symbol, 'Aantal': item['support'],
                         'Precision': item['precision'], 'Recall': item['recall'], 'F1': item['f1']})
        st.dataframe(rows, hide_index=True, width='stretch', column_config={
            name: st.column_config.NumberColumn(format='percent') for name in ('Precision', 'Recall', 'F1')})
    st.caption('Let vooral op 0, 4, 6, 8 en 9 en de fouten 4 → 0 en 6 → 0. '
               'Early stopping en architectuurkeuze gebruiken dezelfde validatieset. '
               'Deze resultaten zijn geen onafhankelijke test op nieuwe foto’s of handschriften.')

    st.markdown('### Rasterlijnen: inputfilter en retraining')
    input_report_path = Path('runs/architecture_comparisons/20261127-gridline-input-comparison.json')
    if input_report_path.is_file():
        input_report = read_report(input_report_path)
        st.caption(f"Vast model: {input_report.get('architecture')} · run {input_report.get('run_id')} · "
                   f"dezelfde {input_report.get('same_validation_images')} validatiebeelden voor beide invoeren.")
        before = input_report['original']
        after = input_report['filtered_inputs']
        st.dataframe([
            {'Invoer': 'Originele crops', 'Accuracy': before['accuracy'],
             'Balanced accuracy': before['balanced_accuracy'], 'Macro-F1': before['macro_f1']},
            {'Invoer': 'Dezelfde crops na lijnfilter', 'Accuracy': after['accuracy'],
             'Balanced accuracy': after['balanced_accuracy'], 'Macro-F1': after['macro_f1']},
        ], hide_index=True, width='stretch', column_config=metric_columns)
        st.write(f"Na filtering veranderden {input_report['changed_predictions']} voorspellingen: "
                 f"{input_report['correct_to_wrong']} gingen van juist naar fout en "
                 f"{input_report['wrong_to_correct']} van fout naar juist. "
                 f"De filter wijzigde {input_report['filtered_transform']['images_changed']} van "
                 f"{input_report['filtered_transform']['processed_images']} crops.")
        examples = input_report.get('changed_examples', [])
        if examples:
            st.dataframe([{'Bestand': row['file'], 'Werkelijk': row['actual'],
                           'Origineel voorspeld': row['original_prediction'],
                           'Na filter voorspeld': row['filtered_prediction']}
                          for row in examples], hide_index=True, width='stretch')
            preview = Path(input_report.get('changed_examples_image', ''))
            if preview.is_file():
                st.image(str(preview), caption='Crops met een veranderde voorspelling: origineel naast lijnfilter')
    training_report_path = Path('runs/architecture_comparisons/20261127-gridline-training-comparison.json')
    if training_report_path.is_file():
        training_report = read_report(training_report_path)
        original_training_report = read_report(Path('runs/architecture_comparisons/20261126-203058/comparison.json'))
        original_runs = {run['seed']: run for run in original_training_report.get('runs', [])
                         if run.get('model') == 'cnn_v1_extra_pool' and run.get('state') == 'completed'}
        rows = []
        for run in training_report.get('runs', []):
            if run.get('state') != 'completed':
                continue
            baseline = original_runs.get(run['seed'])
            if baseline:
                metrics = baseline['metrics']
                rows.append({'Seed': run['seed'], 'Getraind op': 'Originele crops',
                             'Evaluatie-invoer': 'Origineel',
                             'Accuracy': metrics['accuracy'],
                             'Balanced accuracy': metrics['balanced_accuracy'],
                             'Macro-F1': metrics['macro_f1']})
            for domain, metrics in run.get('evaluation', {}).items():
                rows.append({'Seed': run['seed'], 'Getraind op': 'Lijngefilterd',
                             'Evaluatie-invoer': 'Origineel' if domain == 'original_inputs' else 'Lijngefilterd',
                             'Accuracy': metrics['accuracy'],
                             'Balanced accuracy': metrics['balanced_accuracy'],
                             'Macro-F1': metrics['macro_f1']})
        if rows:
            st.write('De referentie is dezelfde architectuur, getraind op originele crops met dezelfde seed. '
                     'De afgeleide modellen zijn getraind op lijngefilterde crops en op beide invoertypen geëvalueerd.')
            st.dataframe(rows, hide_index=True, width='stretch', column_config=metric_columns)
            if training_report.get('state') == 'completed' and len(training_report.get('runs', [])) >= 2:
                completed_runs = [run for run in training_report['runs'] if run.get('state') == 'completed']
                originals = [original_runs[run['seed']]['metrics']['macro_f1'] for run in completed_runs
                             if run['seed'] in original_runs]
                filtered_raw = [run['evaluation']['original_inputs']['macro_f1'] for run in completed_runs]
                if originals and len(originals) == len(filtered_raw):
                    delta = (sum(filtered_raw) / len(filtered_raw) - sum(originals) / len(originals)) * 100
                    st.write(f"Gemiddeld macro-F1 op originele inputs: **{sum(originals) / len(originals):.1%}** "
                             f"met originele training en **{sum(filtered_raw) / len(filtered_raw):.1%}** "
                             f"na training op gefilterde crops ({delta:+.2f} procentpunt).")
                    st.caption('Deze filter helpt in deze vergelijking niet. Omdat hij 845 crops aanpast en '
                               'ook stukken van symbolen kan verwijderen, zegt dit nog niet dat papierlijnen '
                               'zelf onschadelijk zijn; deze filter is geen zuivere scheiding van lijn en inkt.')
    st.caption('De Pi draait met de originele invoerbewerking. Een lijngefilterd getraind model '
               'vereist dezelfde filter vóór inferentie; deze tabel activeert geen model op de Pi.')
