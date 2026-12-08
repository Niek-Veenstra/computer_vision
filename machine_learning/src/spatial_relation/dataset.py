"""Read externally labeled relation pairs; never infer or generate labels."""

import hashlib
import json
from pathlib import Path

import numpy as np

from .model import CLASS_TO_INDEX, RELATION_CLASSES
from .training import prepare_training_inputs

DATA_ROOT = Path('ml_data/spatial_relations')


def read_dataset(data: bytes) -> dict:
    """JSON object with train/val arrays of source_box, target_box, label records.

    Optional expression_id must occur on every record if used, and expressions
    may not cross splits. All three classes must be represented in training.
    """
    document = json.loads(data)
    if not isinstance(document, dict) or document.get('schema_version') != 1:
        raise ValueError('Verwacht schema_version: 1 met train- en val-lijsten.')
    result = {'sha256': hashlib.sha256(data).hexdigest(), 'counts': {},
              'metadata': document.get('metadata') if isinstance(document.get('metadata'), dict) else {}}
    groups, all_records = {}, []
    for split in ('train', 'val'):
        rows = document.get(split)
        if not isinstance(rows, list) or not rows:
            raise ValueError(f'{split} moet een niet-lege lijst met gelabelde paren zijn.')
        sources, targets, labels = [], [], []
        groups[split] = set()
        for row in rows:
            if not isinstance(row, dict) or not {'source_box', 'target_box', 'label'} <= row.keys():
                raise ValueError(f'{split}: ieder paar vereist source_box, target_box en label.')
            label = row['label']
            if isinstance(label, str) and label in CLASS_TO_INDEX:
                label = CLASS_TO_INDEX[label]
            if type(label) is not int or label not in range(3):
                raise ValueError('Labels moeten RIGHT, SUPERSCRIPT, NONE of 0, 1, 2 zijn.')
            sources.append(row['source_box'])
            targets.append(row['target_box'])
            labels.append(label)
            if 'expression_id' in row:
                if not isinstance(row['expression_id'], str) or not row['expression_id'].strip():
                    raise ValueError('expression_id moet een niet-lege tekst zijn.')
                groups[split].add(row['expression_id'])
        try:
            result[split] = prepare_training_inputs(sources, targets, labels)
        except (ValueError, TypeError) as error:
            raise ValueError(f'Ongeldige geometrie in {split}: {error}') from error
        result['counts'][split] = dict(zip(RELATION_CLASSES, np.bincount(labels, minlength=3).tolist()))
        all_records.extend(rows)
    if any('expression_id' in row for row in all_records) and not all('expression_id' in row for row in all_records):
        raise ValueError('Gebruik expression_id op alle paren of op geen enkel paar.')
    if groups['train'] & groups['val']:
        raise ValueError('Dezelfde expression_id komt voor in training en validatie.')
    if any(count == 0 for count in result['counts']['train'].values()):
        raise ValueError('Training moet voorbeelden van alle drie relaties bevatten.')
    result['has_expression_ids'] = bool(groups['train'])
    return result
