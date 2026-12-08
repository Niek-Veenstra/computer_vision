"""Join Label Studio relation IDs to verified YOLO boxes and expression groups."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

import numpy as np

from .augment_dataset import load_seeds


def convert(export: Path, grouping_manifest: Path, output: Path) -> dict:
    manifest, image, boxes, _ = load_seeds(grouping_manifest)
    tasks = json.loads(export.read_text(encoding='utf-8'))
    matching = [task for task in tasks if Path(task.get('data', {}).get('image', '')).name == Path(manifest['image_member']).name]
    if len(matching) != 1:
        raise ValueError('Expected exactly one task matching the ZIP image.')
    task = matching[0]
    annotations = [a for a in task['annotations'] if not a.get('was_cancelled')]
    if len(annotations) != 1:
        raise ValueError('Select one authoritative annotation before importing.')
    annotation = annotations[0]
    result = annotation['result']
    mapping = {}
    for rectangle in (r for r in result if r['type'] == 'rectanglelabels'):
        value = rectangle['value']
        if rectangle.get('image_rotation', 0) or value.get('rotation', 0):
            raise ValueError('Rotated rectangles require explicit conversion.')
        if (rectangle['original_width'], rectangle['original_height']) != image.size:
            raise ValueError('JSON image dimensions differ from ZIP.')
        x, y, w, h = [value[key] / 100 for key in ('x', 'y', 'width', 'height')]
        expected = np.array([x*image.width, y*image.height, (x+w)*image.width, (y+h)*image.height])
        matches = [i for i, box in boxes.items() if np.allclose(box, expected, atol=1e-5, rtol=0)]
        if len(matches) != 1 or rectangle['id'] in mapping:
            raise ValueError('JSON rectangle does not uniquely match a YOLO box.')
        mapping[rectangle['id']] = matches[0]
    if sorted(mapping.values()) != sorted(boxes):
        raise ValueError('JSON and ZIP must contain the same complete set of boxes.')
    groups = {i: expression['expression_id'] for expression in manifest['expressions'] for i in expression['box_ids']}
    labels, excluded = {}, set()
    for relation in (r for r in result if r['type'] == 'relation'):
        a, b = mapping[relation['from_id']], mapping[relation['to_id']]
        direction = relation.get('direction', 'right')
        if direction == 'left':
            a, b = b, a
        elif direction != 'right':
            raise ValueError('Ambiguous relation direction.')
        if groups[a] != groups[b] or a == b:
            raise ValueError('Relation crosses expression groups or is self-referential.')
        values = relation.get('labels', [])
        if not values:
            excluded.add((a,b))
            continue
        if len(values) != 1 or values[0] not in {'RIGHT', 'SUPERSCRIPT', 'NONE'}:
            raise ValueError('Unsupported relationship labels.')
        if (a,b) in labels and labels[a,b] != values[0]:
            raise ValueError('Conflicting labels for one directed pair.')
        labels[a,b] = values[0]
    if set(labels) & excluded:
        raise ValueError('Both labeled and unlabeled copies of one relation found.')
    negative_rules = {}
    for (a,b), label in labels.items():
        if label not in {'RIGHT', 'SUPERSCRIPT'}:
            continue
        # Reverse positive direction cannot be RIGHT or SUPERSCRIPT here.
        # Require the target center to be strictly to the right in the original.
        if boxes[b][0]+boxes[b][2] > boxes[a][0]+boxes[a][2]:
            negative_rules[b,a] = 'reverse_of_explicit_forward_relation'
        if label == 'RIGHT':
            for (c,d), other in labels.items():
                if b == c and other == 'RIGHT' and a != d:
                    negative_rules[a,d] = 'two_explicit_RIGHT_hops_not_direct'
        if label == 'SUPERSCRIPT':
            for (c,d), other in labels.items():
                if a == c and other == 'RIGHT' and b != d:
                    negative_rules[b,d] = 'exponent_to_following_baseline_symbol'
    negatives = {pair:rule for pair,rule in negative_rules.items() if pair not in labels and pair not in excluded}
    for expression in manifest['expressions']:
        ids = set(expression['box_ids'])
        explicit = [dict(source_id=a, target_id=b, label=label, label_origin='label_studio')
                    for (a,b),label in sorted(labels.items()) if a in ids]
        inferred = [dict(source_id=a, target_id=b, label='NONE', label_origin=rule)
                    for (a,b),rule in sorted(negatives.items()) if a in ids]
        expression['pairs'] = explicit + inferred
        # Display only exported positive edges, never previous interpreted labels.
        expression['right_edges'] = [[a,b] for (a,b),label in sorted(labels.items()) if a in ids and label == 'RIGHT']
        expression['superscripts'] = [[a,b] for (a,b),label in sorted(labels.items()) if a in ids and label == 'SUPERSCRIPT']
        expression.pop('baseline_order', None)
    manifest.update(label_origin='RIGHT/SUPERSCRIPT from explicit Label Studio relations; NONE generated using recorded negative rules',
                    relation_json=str(export), relation_json_sha256=hashlib.sha256(export.read_bytes()).hexdigest(),
                    task_id=task['id'], annotation_id=annotation['id'],
                    explicit_relation_counts=dict(Counter(labels.values())), generated_negative_count=len(negatives),
                    excluded_unlabeled_pairs=sorted(excluded),
                    grouping_origin='30 visual expression groups; every exported relation stays within its group')
    output.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('export', type=Path)
    parser.add_argument('grouping_manifest', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = convert(args.export, args.grouping_manifest, args.output)
    print(json.dumps({key:result[key] for key in ('explicit_relation_counts', 'generated_negative_count', 'excluded_unlabeled_pairs')}, indent=2))
