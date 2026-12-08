"""Create dated single-class detector datasets from existing page annotations."""

from datetime import datetime
import hashlib
import json
from pathlib import Path
import random
import shutil
import zipfile

from PIL import Image
import yaml

from dataset.util.staging import dataset_staging_directory
from dataset.util.yolo_annotations import parse_annotation
from dataset.util.augment_yolo_dataset import EXTENSIONS, inspect_source

ROOT = Path(__file__).resolve().parents[2]
VERSIONS = ROOT / 'ml_data/dataset_versions/yolo'


def build_dataset(source: Path, *, validation_ratio: float = 0.2, seed: int = 42,
                  versions_dir: Path = VERSIONS) -> Path:
    if not 0 < validation_ratio < 1:
        raise ValueError('Validatiefractie moet tussen 0 en 1 liggen.')
    source = Path(source).resolve()
    versions_dir.mkdir(parents=True, exist_ok=True)
    destination = versions_dir / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    with dataset_staging_directory(versions_dir, '.yolo-') as stage:
        raw = source
        if source.is_file():
            raw = stage / 'source_export'
            raw.mkdir()
            with zipfile.ZipFile(source) as archive:
                for member in archive.infolist():
                    relative = Path(member.filename)
                    target = (raw / relative).resolve()
                    if relative.is_absolute() or not target.is_relative_to(raw.resolve()):
                        raise ValueError('Onveilig pad in ZIP.')
                    if member.is_dir():
                        continue
                    if not relative.parts or relative.parts[0] not in {'images', 'labels', 'classes.txt', 'notes.json'}:
                        raise ValueError('ZIP moet images/, labels/ en classes.txt bevatten aan de hoofdmap.')
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member) as content, target.open('wb') as output:
                        shutil.copyfileobj(content, output)
        classes = (raw / 'classes.txt').read_text(encoding='utf-8-sig').splitlines()
        if not classes:
            raise ValueError('classes.txt is leeg.')
        images = sorted(p for p in (raw / 'images').glob('*') if p.suffix.lower() in EXTENSIONS)
        if len({p.stem for p in images}) != len(images):
            raise ValueError('Afbeeldingen moeten unieke bestandsstammen hebben.')
        if {p.stem for p in images} != {p.stem for p in (raw / 'labels').glob('*.txt')}:
            raise ValueError('Iedere afbeelding moet exact één bijbehorend labelbestand hebben.')
        records, duplicates = {}, 0
        for image in images:
            with Image.open(image) as opened:
                opened.verify()
            label = raw / 'labels' / (image.stem + '.txt')
            boxes = []
            for line in label.read_text(encoding='utf-8').splitlines():
                if not line.strip():
                    continue
                cls, x, y, w, h = parse_annotation(line, str(label))
                if cls >= len(classes) or min(x-w/2, y-h/2) < -1e-6 or max(x+w/2, y+h/2) > 1+1e-6:
                    raise ValueError(f'Ongeldige klasse of box buiten afbeelding: {label.name}')
                boxes.append((0, x, y, w, h))
            digest = hashlib.sha256(image.read_bytes()).hexdigest()
            if digest in records:
                if sorted(boxes) != sorted(records[digest][2]):
                    raise ValueError('Identieke bronafbeeldingen hebben verschillende annotaties.')
                duplicates += 1
                continue
            records[digest] = (image, label, boxes)
        keys = sorted(records)
        if len(keys) < 2:
            raise ValueError('Minstens twee verschillende bronafbeeldingen nodig voor train en validatie.')
        random.Random(seed).shuffle(keys)
        count_val = min(len(keys)-1, max(1, round(len(keys)*validation_ratio)))
        validation = set(keys[:count_val])
        entries = []
        counts = {split: {'images': 0, 'boxes': 0} for split in ('train', 'val')}
        for digest in keys:
            image, label, boxes = records[digest]
            split = 'val' if digest in validation else 'train'
            for kind in ('images', 'labels', 'original_labels'):
                (stage / kind / split).mkdir(parents=True, exist_ok=True)
            shutil.copy2(image, stage / 'images' / split / image.name)
            shutil.copy2(label, stage / 'original_labels' / split / label.name)
            (stage / 'labels' / split / label.name).write_text(''.join(
                '0 ' + ' '.join(f'{v:.10f}' for v in box[1:]) + '\n' for box in boxes), encoding='utf-8')
            counts[split]['images'] += 1
            counts[split]['boxes'] += len(boxes)
            entries.append(dict(image=image.name, split=split, sha256=digest,
                                label_sha256=hashlib.sha256(label.read_bytes()).hexdigest()))
        if any(counts[split]['boxes'] == 0 for split in counts):
            raise ValueError('Training en validatie moeten beide geannoteerde symbolen bevatten; kies een andere verdeling.')
        (stage / 'dataset.yaml').write_text(yaml.safe_dump(dict(
            path=str(destination.resolve()), train='images/train', val='images/val', names={0: 'symbol'}, nc=1)), encoding='utf-8')
        (stage / 'dataset_version.json').write_text(json.dumps(dict(
            version=destination.name, source=str(source), counts=counts, seed=seed,
            validation_ratio=validation_ratio, split_policy='whole source image; identical files deduplicated',
            duplicate_images_removed=duplicates, source_classes=classes, entries=entries), indent=2), encoding='utf-8')
        # Source export is retained under ml_data for provenance when uploaded.
        inspect_source(stage)
        stage.rename(destination)
    return destination


def inspect_dataset(path: Path) -> tuple[dict, str]:
    """Validate the supported layout, class contract and split separation."""
    names, entries = inspect_source(path)
    if names != ['symbol']:
        raise ValueError('Deze detector verwacht één klasse: symbol.')
    config = yaml.safe_load((path / 'dataset.yaml').read_text(encoding='utf-8'))
    if Path(config.get('path', '')).resolve() != path.resolve():
        raise ValueError('dataset.yaml moet naar de eigen datasetmap verwijzen. Maak een nieuwe versie via Dataset.')
    hashes, counts = {}, {}
    fingerprint = hashlib.sha256()
    for split, items in entries.items():
        hashes[split] = set()
        counts[split] = {'images': len(items), 'boxes': sum(len(labels) for _, _, labels in items)}
        if counts[split]['boxes'] == 0:
            raise ValueError(f'{split} bevat geen gelabelde symbolen.')
        for image, label, _ in items:
            digest = hashlib.sha256(image.read_bytes()).hexdigest()
            hashes[split].add(digest)
            fingerprint.update(f'{split}:{image.name}:{digest}:'.encode())
            fingerprint.update(label.read_bytes())
    if hashes['train'] & hashes['val']:
        raise ValueError('Identieke bronafbeeldingen komen voor in training en validatie.')
    return counts, fingerprint.hexdigest()
