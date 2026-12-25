# Detection models

Both run on this computer with ONNX Runtime. Apache-2.0, see `LICENSE-APACHE-2.0`.

| File | What | Source | Changes |
|---|---|---|---|
| `subject.onnx` | U2-Net-p, finds the main subject | [xuebinqin/U-2-Net](https://github.com/xuebinqin/U-2-Net), ONNX file from the [rembg](https://github.com/danielgatis/rembg) releases | None |
| `scene.onnx` | DeepLab v3 with MobileNetV2, trained on ADE20K. Only its sky class is used | [tensorflow/models](https://github.com/tensorflow/models/tree/master/research/deeplab) | Converted to ONNX with tf2onnx, and one resize factor rounded up so the output keeps its size |
