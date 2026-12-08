"""Create a dated train-only random-line augmentation and a local before/after gallery."""

import argparse
import hashlib
import html
import json
import math
import os
import random
import shutil
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from dataset.util.staging import dataset_staging_directory
from symbol_classifier.dataset_versions import (
    VERSIONS_DIR, dataset_details, dataset_fingerprint, resolve_dataset_version,
)


def draw_random_lines(
    image: Image.Image, rng: random.Random, *, min_lines: int = 2, max_lines: int = 5,
    min_width_percent: float = 1.0, max_width_percent: float = 3.0,
    min_width_pixels: int = 2, min_angle: float = 0.0, max_angle: float = 180.0,
    min_intensity: int = 30, max_intensity: int = 230,
    grayscale_probability: float = 0.5,
    angle_ranges: list[list[float]] | None = None,
    angle_weights: list[float] | None = None,
) -> tuple[Image.Image, list[dict]]:
    """Draw 2–5 opaque lines through random interior points, clipped at crop edges.

    Width is 1–3% of the shortest side (minimum two pixels). Half the
    lines are grayscale, half RGB. Intensities cover 30–230 per channel.
    """
    if not (isinstance(min_lines, int) and isinstance(max_lines, int) and 1 <= min_lines <= max_lines <= 20):
        raise ValueError('Aantal lijnen moet tussen 1 en 20 liggen, minimum <= maximum.')
    if not 0.1 <= min_width_percent <= max_width_percent <= 20:
        raise ValueError('Lijndikte moet tussen 0,1 en 20% liggen, minimum <= maximum.')
    if not isinstance(min_width_pixels, int) or not 1 <= min_width_pixels <= 20:
        raise ValueError('Minimale pixeldikte moet tussen 1 en 20 liggen.')
    if not 0 <= min_angle <= max_angle <= 180:
        raise ValueError('Hoeken moeten tussen 0 en 180 graden liggen, minimum <= maximum.')
    ranges = [(min_angle, max_angle)] if angle_ranges is None else angle_ranges
    if not ranges or any(
        not isinstance(pair, (list, tuple)) or len(pair) != 2
        or not all(isinstance(value, (int, float)) for value in pair)
        or not 0 <= pair[0] <= pair[1] <= 180 for pair in ranges
    ):
        raise ValueError('Kies minstens één hoekbereik tussen 0 en 180 graden, minimum <= maximum.')
    if angle_weights is not None and (
        len(angle_weights) != len(ranges)
        or any(not isinstance(weight, (int, float)) or not math.isfinite(weight) or weight < 0 for weight in angle_weights)
        or not math.isfinite(sum(angle_weights)) or sum(angle_weights) <= 0
    ):
        raise ValueError('Geef elk hoekbereik een niet-negatief gewicht; minstens één gewicht moet groter dan nul zijn.')
    if not (isinstance(min_intensity, int) and isinstance(max_intensity, int) and 0 <= min_intensity <= max_intensity <= 255):
        raise ValueError('Intensiteit moet tussen 0 en 255 liggen, minimum <= maximum.')
    if not 0 <= grayscale_probability <= 1:
        raise ValueError('Aandeel grijze lijnen moet tussen 0 en 1 liggen.')
    result = image.convert('RGB')
    draw = ImageDraw.Draw(result)
    width, height = result.size
    radius = math.hypot(width, height)
    lines = []
    for _ in range(rng.randint(min_lines, max_lines)):
        if len(ranges) == 1:
            low_angle, high_angle = ranges[0]
        elif angle_weights is None:
            low_angle, high_angle = rng.choice(ranges)
        else:
            low_angle, high_angle = rng.choices(ranges, weights=angle_weights, k=1)[0]
        angle = math.radians(rng.uniform(low_angle, high_angle))
        cx, cy = rng.uniform(0.1, 0.9) * (width - 1), rng.uniform(0.1, 0.9) * (height - 1)
        dx, dy = math.cos(angle) * radius, math.sin(angle) * radius
        thickness = max(min_width_pixels, round(rng.uniform(min_width_percent / 100, max_width_percent / 100) * min(width, height)))
        intensity = rng.randint(min_intensity, max_intensity)
        color = (intensity,) * 3 if rng.random() < grayscale_probability else tuple(rng.randint(min_intensity, max_intensity) for _ in range(3))
        endpoints = ((round(cx - dx), round(cy - dy)), (round(cx + dx), round(cy + dy)))
        draw.line(endpoints, fill=color, width=thickness)
        lines.append(dict(angle_degrees=math.degrees(angle), width_pixels=thickness,
                          rgb=color, endpoints=endpoints))
    return result, lines


def create_version(version: str | None, seed: int = 42) -> Path:
    source = resolve_dataset_version(version).resolve()
    before = dataset_details(source)
    fingerprint = dataset_fingerprint(source)
    metadata = json.loads((source.parent / 'dataset_version.json').read_text(encoding='utf-8'))
    stamp = datetime.now()
    destination = VERSIONS_DIR / stamp.strftime('%Y%m%d-%H%M%S-%f')
    records = []
    with dataset_staging_directory(VERSIONS_DIR, prefix='.random-lines-') as stage:
        for name in ('images', 'labels', 'original_labels', 'classes.txt', 'notes.json'):
            path = source.parent / name
            if path.is_dir():
                shutil.copytree(path, stage / name)
            elif path.is_file():
                shutil.copy2(path, stage / name)
        shutil.copytree(source, stage / 'classifier')
        for path in sorted((source / 'train').glob('class_*/*.png')):
            relative = path.relative_to(source)
            image_seed = int.from_bytes(hashlib.sha256(f'{seed}:{relative.as_posix()}'.encode()).digest()[:8], 'big')
            with Image.open(path) as original:
                result, lines = draw_random_lines(original, random.Random(image_seed))
            result.save(stage / 'classifier' / relative)
            records.append(dict(path=relative.as_posix(), seed=image_seed, lines=lines))
        if dataset_details(stage / 'classifier') != before:
            raise ValueError('Class counts changed')
        # Validation must remain byte-identical; this is a training augmentation.
        for path in (source / 'val').glob('class_*/*.png'):
            if path.read_bytes() != (stage / 'classifier' / path.relative_to(source)).read_bytes():
                raise ValueError('Validation image changed')
        record = {
            **{key: value for key, value in metadata.items() if key != 'display_name'},
            'version': destination.name,
            'imported_at': stamp.isoformat(), 'parent_version': source.parent.name,
            'parent_fingerprint': fingerprint, 'dataset_fingerprint': dataset_fingerprint(stage / 'classifier'),
            'split': {'policy': 'preserved exactly from parent dataset'},
            'transforms': [*metadata.get('transforms', []), {
                'name': 'random_lines', 'algorithm_version': 2,
                'scope': 'classifier/train only; validation and raw pages unchanged',
                'processed_images': len(records), 'static_augmentation': True,
                'parameters': {'seed': seed, 'line_count': [2, 5], 'angle_degrees': [0, 180],
                               'width_fraction_of_short_side': [0.01, 0.03], 'minimum_width_pixels': 2,
                               'channel_intensity': [30, 230], 'grayscale_probability': 0.5, 'opacity': 1.0},
            }],
        }
        (stage / 'random_lines_manifest.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
        (stage / 'dataset_version.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
        stage.rename(destination)
    if dataset_fingerprint(source) != fingerprint:
        raise ValueError('Source fingerprint changed')

    gallery = Path('ml_data/diagnostics/random_lines') / destination.name
    gallery.mkdir(parents=True, exist_ok=False)
    symbols = before['symbols']
    cards = []
    for index, record in enumerate(records):
        relative = Path(record['path'])
        symbol = symbols[int(relative.parent.name.split('_')[1])]
        pair = Image.new('RGB', (320, 180), '#eeeeee')
        for x, root in ((0, source), (160, destination / 'classifier')):
            with Image.open(root / relative) as image:
                preview = ImageOps.contain(image.convert('RGB'), (156, 156))
            pair.paste(preview, (x + (160 - preview.width) // 2, (156 - preview.height) // 2))
        draw = ImageDraw.Draw(pair)
        draw.text((8, 160), 'Origineel', fill='black')
        draw.text((168, 160), f'{len(record["lines"])} lijnen', fill='black')
        pair.save(gallery / f'{index:04d}.jpg', quality=85)
        href = Path(os.path.relpath(destination / 'classifier' / relative, gallery)).as_posix()
        cards.append(f'<article data-symbol="{html.escape(symbol, quote=True)}"><a href="{html.escape(href, quote=True)}">'
                     f'<img loading="lazy" src="{index:04d}.jpg" width="320" height="180"></a>'
                     f'<b>{html.escape(symbol)}</b><p>{html.escape(relative.name)}</p></article>')
    options = ''.join(f'<option>{html.escape(symbol)}</option>' for symbol in symbols)
    document = f'''<!doctype html><html lang="nl"><meta charset="utf-8"><title>Random lijnen · voor/na</title>
<style>body{{font:16px system-ui;margin:30px;background:#fafafa}}main{{display:flex;flex-wrap:wrap;gap:12px}}article{{width:320px;background:white;padding:10px;border:1px solid #ddd}}article p{{font-size:12px;overflow-wrap:anywhere}}article[hidden]{{display:none}}select{{padding:8px}}</style>
<h1>Random lijnen · voor/na</h1><p>Dataset {destination.name}, bron {source.parent.name}.</p>
<p>{len(records)} trainingsbeelden met elk 2–5 lijnen; alle {sum(before['counts']['val'].values())} validatiebeelden ongewijzigd.
Hoeken 0–180°, dikte 1–3% van de kortste zijde (minimaal 2 pixels), grijs of RGB met intensiteiten 30–230. Seed {seed}.</p>
<p>Vaste augmentatie, geen nieuwe lijnen per epoch. Dit voegt lijnen toe en bedekt plaatselijk inkt; het verwijdert geen rasterlijnen.
Het effect op modelkwaliteit is nog niet gemeten. Klik op een beeld voor de volledige bewerkte afbeelding.</p>
<label>Klasse <select id="symbol"><option value="">Alle</option>{options}</select></label><p id="count"></p><main>
{''.join(cards)}</main><script>
const select=document.getElementById('symbol');function filter(){{let n=0;document.querySelectorAll('article').forEach(el=>{{el.hidden=select.value!==''&&el.dataset.symbol!==select.value;if(!el.hidden)n++}});document.getElementById('count').textContent=n+' beelden'}}select.addEventListener('change',filter);filter();
</script></html>'''
    (gallery / 'report.html').write_text(document, encoding='utf-8')
    # A balanced sample for quick visual inspection, deterministic across runs.
    sample = []
    for class_index in range(len(symbols)):
        indices = [i for i, row in enumerate(records) if Path(row['path']).parent.name == f'class_{class_index}']
        sample.append(random.Random(seed + class_index).choice(indices))
    contact = Image.new('RGB', (960, math.ceil(len(sample) / 3) * 200), 'white')
    draw = ImageDraw.Draw(contact)
    for i, index in enumerate(sample):
        with Image.open(gallery / f'{index:04d}.jpg') as pair:
            contact.paste(pair, ((i % 3) * 320, (i // 3) * 200))
        draw.text(((i % 3) * 320 + 8, (i // 3) * 200 + 182), symbols[i], fill='black')
    contact.save(gallery / 'sample.jpg')
    print(json.dumps({'dataset': str(destination), 'report': str(gallery / 'report.html'),
                      'sample': str(gallery / 'sample.jpg'), 'train': len(records),
                      'validation_unchanged': sum(before['counts']['val'].values())}), flush=True)
    return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version')
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    create_version(args.version, args.seed)
