"""Augment explicitly reviewed relation seeds without mixing expressions across splits."""

import argparse
from collections import Counter
from datetime import datetime
import hashlib
import html
import io
import json
from pathlib import Path
import random
import zipfile

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from .dataset import read_dataset
from .features import extract_pair_features

ROOT = Path(__file__).resolve().parents[2]
CLASSES = ('RIGHT', 'SUPERSCRIPT', 'NONE')


def jitter_pair(row: dict, rng: random.Random, width: int, height: int) -> dict:
    """Small independent center/size noise, with bounded feature and topology changes.

    Labels remain inherited from the seed; bounds reduce but cannot prove semantic
    preservation. No image pixels are generated, and no global-scale-only variants.
    """
    original = extract_pair_features(row['source_box'], row['target_box'])
    for _ in range(500):
        boxes = []
        for key in ('source_box', 'target_box'):
            x1, y1, x2, y2 = row[key]
            w, h = x2-x1, y2-y1
            cx, cy = (x1+x2)/2 + rng.uniform(-0.03, 0.03)*w, (y1+y2)/2 + rng.uniform(-0.03, 0.03)*h
            w, h = w*rng.uniform(0.9, 1.1), h*rng.uniform(0.9, 1.1)
            boxes.append([cx-w/2, cy-h/2, cx+w/2, cy+h/2])
        if any(b[0] < 0 or b[1] < 0 or b[2] > width or b[3] > height for b in boxes):
            continue
        features = extract_pair_features(*boxes)
        # Preserve center ordering, baseline side, horizontal-gap sign and overlaps.
        directions = np.array([0, 1, 4, 5])
        definite = np.abs(original[directions]) > 1e-6
        if not np.array_equal(np.sign(features[directions][definite]), np.sign(original[directions][definite])):
            continue
        if np.any(np.abs(features[directions][~definite]) > 0.03):
            continue
        if not np.array_equal(features[6:] > 0, original[6:] > 0):
            continue
        if np.max(np.abs(features-original)) > 0.15 or np.array_equal(features, original):
            continue
        return {**row, 'source_box': boxes[0], 'target_box': boxes[1], 'synthetic': True}
    raise ValueError(f'Could not safely perturb pair {row["pair_id"]}')


def load_seeds(manifest_path: Path):
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if 'relation_json_sha256' in manifest:
        if hashlib.sha256((ROOT / manifest['relation_json']).read_bytes()).hexdigest() != manifest['relation_json_sha256']:
            raise ValueError('Relation export differs from the imported manifest.')
    archive_path = ROOT / manifest['archive']
    if hashlib.sha256(archive_path.read_bytes()).hexdigest() != manifest['archive_sha256']:
        raise ValueError('Source archive differs from reviewed manifest.')
    with zipfile.ZipFile(archive_path) as archive:
        image = Image.open(io.BytesIO(archive.read(manifest['image_member']))).convert('RGB')
        lines = archive.read(manifest['label_member']).decode('utf-8').splitlines()
    boxes = {}
    for i, line in enumerate((line for line in lines if line.strip()), 1):
        _, x, y, w, h = map(float, line.split())
        boxes[i] = [(x-w/2)*image.width, (y-h/2)*image.height, (x+w/2)*image.width, (y+h/2)*image.height]
        extract_pair_features(boxes[i], boxes[i])
    rows, seen, expression_ids = [], [], set()
    for expression in manifest['expressions']:
        identifier = expression['expression_id']
        if identifier in expression_ids:
            raise ValueError('Duplicate expression ID.')
        expression_ids.add(identifier)
        ids = expression['box_ids']
        seen.extend(ids)
        if 'pairs' in expression:
            for pair in expression['pairs']:
                source, target = pair['source_id'], pair['target_id']
                if source == target or source not in ids or target not in ids or pair['label'] not in CLASSES:
                    raise ValueError('Invalid explicit pair.')
                rows.append(dict(source_box=boxes[source], target_box=boxes[target], label=pair['label'],
                                 expression_id=identifier, source_id=source, target_id=target,
                                 pair_id=f'{identifier}:{source}:{target}', synthetic=False,
                                 label_origin=pair['label_origin']))
            continue
        chain = expression['baseline_order']
        right = set(zip(chain, chain[1:]))
        sup = {tuple(edge) for edge in expression['superscripts']}
        if len(set(chain)) != len(chain) or right & sup or any(a == b or a not in ids or b not in ids for a,b in right | sup):
            raise ValueError('Invalid or conflicting relation annotations.')
        if set(chain) | {target for _, target in sup} != set(ids):
            raise ValueError('Unassigned box in expression.')
        for source in ids:
            for target in ids:
                if source == target:
                    continue
                label = 'RIGHT' if (source,target) in right else 'SUPERSCRIPT' if (source,target) in sup else 'NONE'
                rows.append(dict(source_box=boxes[source], target_box=boxes[target], label=label,
                                 expression_id=identifier, source_id=source, target_id=target,
                                 pair_id=f'{identifier}:{source}:{target}', synthetic=False))
    if sorted(seen) != sorted(boxes):
        raise ValueError('Every source box must belong to exactly one expression.')
    return manifest, image, boxes, rows


def _svg_pair(row, original):
    all_boxes = [original[k] for k in ('source_box', 'target_box')] + [row[k] for k in ('source_box', 'target_box')]
    lo = np.min(np.array(all_boxes)[:, :2], axis=0)-10
    hi = np.max(np.array(all_boxes)[:, 2:], axis=0)+10
    size = hi-lo
    shapes = []
    for record, dash in ((original, True), (row, False)):
        for key,color in (('source_box','#1565c0'), ('target_box','#e56a00')):
            x1,y1,x2,y2 = record[key]
            shapes.append(f'<rect x="{x1}" y="{y1}" width="{x2-x1}" height="{y2-y1}" fill="none" stroke="{color}" stroke-width="2" vector-effect="non-scaling-stroke" '+('stroke-dasharray="4 4" opacity="0.35"' if dash else '')+'/>')
    return f'<svg width="300" height="160" viewBox="{lo[0]} {lo[1]} {size[0]} {size[1]}">'+''.join(shapes)+'</svg>'


def generate(manifest_path: Path, *, per_class=2000, seed=42, validation_fraction=0.2) -> Path:
    if per_class < 1 or not 0 < validation_fraction < 1:
        raise ValueError('Invalid generation settings.')
    manifest, image, boxes, originals = load_seeds(manifest_path)
    rng = random.Random(seed)
    expression_ids = sorted({row['expression_id'] for row in originals})
    rng.shuffle(expression_ids)
    count_val = max(1, min(len(expression_ids)-1, round(len(expression_ids)*validation_fraction)))
    val_ids = set(expression_ids[:count_val])
    validation = [row for row in originals if row['expression_id'] in val_ids]
    training = [row for row in originals if row['expression_id'] not in val_ids]
    counts = Counter(row['label'] for row in training)
    if set(counts) != set(CLASSES) or set(row['label'] for row in validation) != set(CLASSES):
        raise ValueError('Both expression splits must cover all classes; choose another seed.')
    target_count = max(per_class, max(counts.values()))
    generated = []
    for label in CLASSES:
        seeds = [row for row in training if row['label'] == label]
        # Round-robin allocation distributes noise across all available seed pairs.
        rng.shuffle(seeds)
        for index in range(target_count - len(seeds)):
            augmented = jitter_pair(seeds[index % len(seeds)], rng, image.width, image.height)
            augmented['variant_index'] = index
            generated.append(augmented)
    training.extend(generated)
    rng.shuffle(training)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    output = ROOT / 'ml_data/spatial_relations' / (stamp + '.json')
    review = ROOT / 'ml_data/diagnostics/spatial_augmentation' / stamp
    metadata = dict(source_archive=manifest['archive'], archive_sha256=manifest['archive_sha256'],
                    manifest_sha256=hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
                    label_origin=manifest['label_origin'], seed=seed, source_images=1,
                    source_boxes=len(boxes), expressions=len(expression_ids),
                    train_expressions=sorted(set(expression_ids)-val_ids), val_expressions=sorted(val_ids),
                    original_train_counts=dict(counts), augmented_train_counts=dict(Counter(r['label'] for r in generated)),
                    validation_counts=dict(Counter(r['label'] for r in validation)),
                    generation=dict(center_jitter_fraction=0.03, size_scale=[0.9,1.1], max_feature_change=0.15,
                                    preserved='center order, baseline side, gap sign, overlap presence'),
                    limitation='One source photograph; formula-level holdout only. Assistant-interpreted seed labels need user review. Synthetic variants are not independent observations.')
    if 'relation_json_sha256' in manifest:
        metadata.update({key:manifest[key] for key in ('relation_json', 'relation_json_sha256', 'task_id', 'annotation_id', 'explicit_relation_counts', 'generated_negative_count', 'excluded_unlabeled_pairs', 'grouping_origin')})
        metadata['limitation'] = 'One source photograph; formula-level holdout only. Positive labels from Label Studio; generated NONE labels use explicit negative rules. Synthetic variants are not independent observations.'
    document = dict(schema_version=1, metadata=metadata, train=training, val=validation)
    encoded = json.dumps(document, indent=2).encode()
    read_dataset(encoded)
    output.parent.mkdir(parents=True, exist_ok=True)
    review.mkdir(parents=True, exist_ok=False)
    output.write_bytes(encoded)
    (review / 'summary.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    # Show each source expression, box IDs and directed positive relations.
    expressions_html = []
    for expression in manifest['expressions']:
        selected = np.array([boxes[i] for i in expression['box_ids']])
        low = np.maximum(0, selected[:, :2].min(axis=0)-25).astype(int)
        high = np.minimum(image.size, selected[:, 2:].max(axis=0)+25).astype(int)
        crop = image.crop((*low, *high))
        draw = ImageDraw.Draw(crop)
        for i in expression['box_ids']:
            x1,y1,x2,y2 = boxes[i]
            draw.rectangle((x1-low[0],y1-low[1],x2-low[0],y2-low[1]), outline='blue', width=2)
            draw.text((x1-low[0],y1-low[1]-12), str(i), fill='blue', stroke_width=1, stroke_fill='white')
        identifier = expression['expression_id']
        crop.save(review / (identifier+'.jpg'))
        baseline = ', '.join(f'{a} → {b}' for a,b in expression['right_edges']) if 'right_edges' in expression else ' → '.join(map(str, expression['baseline_order']))
        superscripts = ', '.join(f'{a} → {b}' for a,b in expression['superscripts']) or 'geen'
        expressions_html.append(f'<section><h3>{identifier} · {"validatie" if identifier in val_ids else "training"}</h3><img style="max-width:100%" src="{identifier}.jpg"><p>RIGHT: {baseline}<br>SUPERSCRIPT: {superscripts}</p></section>')
    original_by_id = {row['pair_id']:row for row in originals}
    previews = []
    preview_rng = random.Random(seed)
    for split, rows in (('train', training), ('val', validation)):
        for label in CLASSES:
            for synthetic in (False, True):
                subset = [row for row in rows if row['label']==label and row['synthetic']==synthetic]
                for row in preview_rng.sample(subset, min(12,len(subset))):
                    previews.append(f'<article data-label="{label}" data-split="{split}">{_svg_pair(row,original_by_id[row["pair_id"]])}<p>{label} · {split} · {"synthetisch" if synthetic else "origineel"}<br>{html.escape(row["pair_id"])}</p></article>')
    report = f'''<!doctype html><html lang="nl"><meta charset="utf-8"><title>MLP datasetcontrole</title>
<style>body{{font:16px system-ui;margin:30px;background:#fafafa}}section{{padding:16px;border:1px solid #ccc;margin:12px 0}}main{{display:flex;flex-wrap:wrap;gap:12px}}article{{background:white;border:1px solid #ccc;padding:10px;width:300px}}article[hidden]{{display:none}}select{{padding:8px}}</style>
<h1>MLP-dataset · {stamp}</h1><p>{len(training)} trainingsparen, waarvan {len(generated)} synthetisch. {len(validation)} originele validatieparen. 30 formules op één bronfoto.</p>
<p>Labelbron: {html.escape(metadata['label_origin'])}. Splits zijn per formule; dit meet geen generalisatie naar andere foto's. Verbindingen zonder label zijn uitgesloten.</p>
<h2>Variaties bekijken (steekproef)</h2><p>Blauw = bron, oranje = doel. Gestippeld = originele boxes; doorgetrokken = variant. Varianten wijzigen alleen geometrie, geen pixels.</p>
<select id="label"><option value="">Alle relaties</option><option>RIGHT</option><option>SUPERSCRIPT</option><option>NONE</option></select>
<select id="split"><option value="">Alle splits</option><option>train</option><option>val</option></select><main>{''.join(previews)}</main>
<h2>Alle basisformules en labels</h2><p>RIGHT toont de opgenomen opvolgers. SUPERSCRIPT koppelt basis aan exponent. NONE gebruikt uitsluitend de opgeslagen negatieve voorbeelden; ontbrekende relaties zijn geen automatische negatieve labels. Samengestelde wortelboxes blijven één symbool volgens de bronannotaties.</p>{''.join(expressions_html)}
<script>function filter(){{document.querySelectorAll('article').forEach(el=>{{el.hidden=['label','split'].some(id=>{{let v=document.getElementById(id).value;return v&&el.dataset[id]!==v}})}})}}document.querySelectorAll('select').forEach(el=>el.onchange=filter);</script></html>'''
    (review/'report.html').write_text(report, encoding='utf-8')
    print(json.dumps(dict(dataset=str(output), report=str(review/'report.html'), **metadata), indent=2))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--per-class', type=int, default=2000)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    generate(args.manifest, per_class=args.per_class, seed=args.seed)
