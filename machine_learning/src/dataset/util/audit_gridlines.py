"""Read-only raster-line screening of dated classifier crops, with a review report.

Run: python -m dataset.util.audit_gridlines --version <dated-version>
Detections are candidates, not ground-truth labels or a count of ink intersections.
"""

import argparse
import csv
import html
import json
import os
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from dataset.util.remove_paper_lines import remove_paper_lines
from symbol_classifier.dataset_versions import resolve_dataset_version


def audit_dataset(version: str | None = None) -> Path:
    source = resolve_dataset_version(version).resolve()
    output = Path('ml_data/diagnostics/gridlines') / source.parent.name / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    output.mkdir(parents=True, exist_ok=False)
    symbols = (source.parent / 'classes.txt').read_text(encoding='utf-8').splitlines()
    parameters = dict(min_length=0.65, max_angle=10.0, line_width=7, ink_contrast=100.0)
    records, cards = [], []
    for split in ('train', 'val'):
        for path in sorted((source / split).glob('class_*/*.png')):
            with Image.open(path) as opened:
                original = opened.convert('RGB')
            _, mask_image = remove_paper_lines(original, **parameters)
            mask = np.asarray(mask_image) > 0
            pixels = int(mask.sum())
            candidate = pixels > 0
            symbol = symbols[int(path.parent.name.split('_')[1])]
            record = dict(path=path.relative_to(source).as_posix(), split=split,
                          symbol=symbol, candidate=candidate, mask_pixels=pixels,
                          mask_percent=round(100 * pixels / mask.size, 3))
            records.append(record)
            # Thumbnails and detection overlays are diagnostic images under ml_data.
            preview = ImageOps.contain(original, (160, 160))
            overlay = np.asarray(original).copy()
            overlay[mask] = (0.45 * overlay[mask] + 0.55 * np.array([255, 40, 40])).astype(np.uint8)
            marked = ImageOps.contain(Image.fromarray(overlay), (160, 160))
            pair = Image.new('RGB', (320, 160), '#eeeeee')
            pair.paste(preview, (0, 0))
            pair.paste(marked, (160, 0))
            filename = f'{len(records):04d}.jpg'
            pair.save(output / filename, quality=80)
            href = Path(os.path.relpath(path, output)).as_posix()
            cards.append(f'<article data-hit="{int(candidate)}" data-split="{split}" data-symbol="{html.escape(symbol, quote=True)}">'
                         f'<a href="{html.escape(href, quote=True)}"><img loading="lazy" src="{filename}" width="320" height="160"></a>'
                         f'<b>{html.escape(symbol)} · {split} · {"Kandidaat" if candidate else "Niet gedetecteerd"}</b>'
                         f'<p>{html.escape(path.name)}<br>Masker: {record["mask_percent"]}%</p></article>')
    total = len(records)
    hits = sum(row['candidate'] for row in records)
    summary = dict(version=source.parent.name, total=total, candidates=hits,
                   percent=round(100 * hits / total, 2) if total else 0,
                   parameters=parameters, method='Existing Hough continuation detector; nonempty ink-protected mask',
                   limitation='Automatic candidates, not verified labels. Includes border lines; does not establish intersection with symbol ink.',
                   splits={split: dict(total=sum(r['split'] == split for r in records),
                                       candidates=sum(r['candidate'] and r['split'] == split for r in records))
                           for split in ('train', 'val')},
                   classes={symbol: dict(total=sum(r['symbol'] == symbol for r in records),
                                         candidates=sum(r['candidate'] and r['symbol'] == symbol for r in records))
                            for symbol in symbols})
    (output / 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding='utf-8')
    with (output / 'images.csv').open('w', newline='', encoding='utf-8-sig') as file:
        writer = csv.DictWriter(file, fieldnames=['path', 'split', 'symbol', 'candidate', 'mask_pixels', 'mask_percent'])
        writer.writeheader()
        writer.writerows(records)
    class_rows = ''.join(f'<tr><td>{html.escape(s)}</td><td>{v["candidates"]}</td><td>{v["total"]}</td></tr>' for s,v in summary['classes'].items())
    options = ''.join(f'<option value="{html.escape(s, quote=True)}">{html.escape(s)}</option>' for s in symbols)
    document = '''<!doctype html><html lang="nl"><meta charset="utf-8"><title>Rasterlijncontrole</title>
<style>body{font:16px system-ui;margin:30px;background:#fafafa;color:#222}main{display:flex;flex-wrap:wrap;gap:14px}article{background:white;padding:10px;width:320px;border:1px solid #ddd}article p{font-size:12px;overflow-wrap:anywhere}select{padding:8px;margin:10px}td,th{padding:4px 20px;text-align:left}img{object-fit:contain}article[hidden]{display:none}</style>
'''
    document += f'<h1>Rasterlijncontrole · {source.parent.name}</h1><p><strong>{hits} / {total} ({summary["percent"]}%) automatische kandidaten.</strong></p>'
    document += '<p>Een kandidaat heeft een lange bijna horizontale of verticale lijn volgens de bestaande Hough-detector. Ook lijnen langs de rand tellen mee. Dit bewijst niet dat de lijn de inkt kruist. Rechte penstreken kunnen foutpositief zijn; vage, korte of onderbroken lijnen kunnen worden gemist. Niet gedetecteerd betekent dus niet gegarandeerd lijnvrij.</p><p>Links: origineel. Rechts: rood detectiemasker na inktbescherming. Klik voor het originele bestand. Bronafbeeldingen zijn ongewijzigd.</p>'
    document += f'<details><summary>Aantallen per klasse</summary><table><tr><th>Symbool</th><th>Kandidaten</th><th>Totaal</th></tr>{class_rows}</table></details>'
    document += f'<label>Detectie <select id="hit"><option value="1">Kandidaten</option><option value="0">Niet gedetecteerd</option><option value="">Alle</option></select></label><label>Split <select id="split"><option value="">Alle</option><option>train</option><option>val</option></select></label><label>Klasse <select id="symbol"><option value="">Alle</option>{options}</select></label><p id="count"></p><main>'
    document += ''.join(cards) + '''</main><script>
const controls=['hit','split','symbol'].map(id=>document.getElementById(id));
function filter(){let n=0;document.querySelectorAll('article').forEach(el=>{el.hidden=controls.some(c=>c.value!==''&&el.dataset[c.id]!==c.value);if(!el.hidden)n++});document.getElementById('count').textContent=n+' afbeeldingen in deze selectie'}
controls.forEach(c=>c.addEventListener('change',filter));filter();</script></html>'''
    (output / 'report.html').write_text(document, encoding='utf-8')
    print(json.dumps(dict(output=str(output), **summary), ensure_ascii=False), flush=True)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', help='Dated dataset version; defaults to newest available')
    args = parser.parse_args()
    audit_dataset(args.version)


if __name__ == '__main__':
    main()
