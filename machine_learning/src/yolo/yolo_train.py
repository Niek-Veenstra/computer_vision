import ultralytics.models as models
model = models.YOLO()
results = model.train(
    data="ml_data/dataset_yolo/dataset.yaml",
    epochs=100,
    imgsz=640,
    batch=16,
    name="symbol-detector"
)
