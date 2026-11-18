import cv2
from pathlib import Path

image_str = input("Enter image from ml_data/source_images.\n")
dataset_basename = input("Enter image basename.\n")

image = cv2.imread(f"ml_data/source_images/{image_str}");
if image is None:
    exit(1)

rois = cv2.selectROIs("Select crop areas",image,showCrosshair=True, fromCenter=False);
Path("ml_data/clipped_images").mkdir(parents=True, exist_ok=True)
for idx,(x,y,w,h) in enumerate(rois):
    roi = image[y:y+h, x:x+w]
    cv2.imwrite(f"./ml_data/clipped_images/{dataset_basename}_{idx}.png",roi)
cv2.waitKey(0);
