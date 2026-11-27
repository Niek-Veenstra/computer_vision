"""Create legacy unsplit crops from an explicitly dated dataset."""

import argparse
from pathlib import Path

import cv2

from symbol_classifier.dataset_versions import resolve_dataset_version


def yolo_to_xyxy(cls, x, y, w, h, img_w, img_h):
    return (
        cls,
        int((x - w / 2) * img_w), int((y - h / 2) * img_h),
        int((x + w / 2) * img_w), int((y + h / 2) * img_h),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-version", help="Defaults to the newest imported dataset")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    source = resolve_dataset_version(args.dataset_version).parent
    destination = args.output or source / "legacy_crops"
    if destination.exists():
        raise FileExistsError(f"Output already exists: {destination}")
    destination.mkdir(parents=True)
    for label in sorted((source / "labels").glob("*.txt")):
        image_path = next((source / "images" / f"{label.stem}{extension}" for extension in (".png", ".jpg", ".jpeg")
                           if (source / "images" / f"{label.stem}{extension}").is_file()), None)
        if image_path is None:
            raise FileNotFoundError(f"No image for {label}")
        image = cv2.imread(str(image_path))
        if image is None:
            raise ValueError(f"Cannot read image: {image_path}")
        height, width = image.shape[:2]
        for index, line in enumerate(label.read_text().splitlines()):
            values = list(map(float, line.split()))
            cls, left, top, right, bottom = yolo_to_xyxy(int(values[0]), *values[1:], width, height)
            crop = image[max(0, top):min(height, bottom), max(0, left):min(width, right)]
            if not crop.size:
                raise ValueError(f"Empty crop in {label}, line {index + 1}")
            folder = destination / f"class_{cls}"
            folder.mkdir(exist_ok=True)
            cv2.imwrite(str(folder / f"{label.stem}_{index}.png"), crop)
    print(f"Dataset ready in: {destination}")


if __name__ == "__main__":
    main()
