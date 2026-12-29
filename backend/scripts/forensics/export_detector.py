"""Get the AI model for edited areas (DiffNet) and turn it into one ONNX file that VERIX runs without PyTorch.

    python -m venv diffnet-env
    diffnet-env/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu
    diffnet-env/bin/pip install timm safetensors onnx onnxruntime numpy
    diffnet-env/bin/python scripts/forensics/export_detector.py

(On Windows: diffnet-env\\Scripts\\pip and diffnet-env\\Scripts\\python.) It downloads 457 MB, writes backend/models/diffnet.onnx
(about 230 MB) and needs about 6 GB of memory once. start.py finds the file by itself; elsewhere set VERIX_TAMPER_MODEL to it.

Mohamed Dhouib, "Efficient Document Tampering Localization with Multi-Level Discrepancy Features and Unified DCT-Quantization
Embedding", ECCV 2026. Code: MIT. LICENCE OF THE WEIGHTS: CC BY-NC 4.0, non-commercial use only. That is why VERIX does not ship
them: do not enable this model in a paid or commercial service.
"""

import argparse
import hashlib
import io
import math
import sys
import types
import urllib.request
import zipfile
from pathlib import Path

COMMIT = "dd688199bd227a5578be2652bf83719bb1ba2f1e"
CODE = f"https://codeload.github.com/Mohamed-Dhouib/diffnet/zip/{COMMIT}"
WEIGHTS = "https://drive.usercontent.google.com/download?id=1I2YsOh8gJNp10ZM0vZx0jrIoYJKQeOPg&export=download&confirm=t"  # 1536_mix.safetensors
WEIGHTS_SHA256 = "f4f653a29fe9d011ec210c706c393f5c2b79f147db5e563c7a3e9c956cd91f40"
SIDE = 512  # the squares app/forensics/detector.py cuts out


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(folder: Path) -> tuple[Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    code, weights = folder / f"DiffNet-{COMMIT}", folder / "1536_mix.safetensors"
    if not code.exists():
        with zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(CODE, timeout=120).read())) as z:
            z.extractall(folder)
    if not weights.exists() or sha256(weights) != WEIGHTS_SHA256:
        print("Downloading the weights (457 MB).")
        urllib.request.urlretrieve(WEIGHTS, weights)
        if sha256(weights) != WEIGHTS_SHA256:
            raise SystemExit("The downloaded weights are not the expected file. Google Drive may have reached its daily limit: try again later,\n"
                             f"or download 1536_mix.safetensors by hand from the project's page and put it in {folder}.")
    return code / "training", weights


def stand_ins() -> None:
    """DiffNet's code names four small building blocks of the OpenMMLab libraries, which are hard to install without a compiler.
    These are the same blocks in plain PyTorch, with the same parameter names, so the published weights fit."""
    import timm.layers
    import torch.nn as nn
    import torch.nn.functional as F

    class Registry:
        def __init__(self) -> None:
            self.known: dict[str, type] = {}

        def register_module(self, name=None):
            def keep(cls):
                self.known[name or cls.__name__] = cls
                return cls
            return keep

        def build(self, config):
            config = dict(config)
            return self.known[config.pop("type")](**config)

    models = Registry()

    class BaseModule(nn.Module):
        def __init__(self, init_cfg=None):
            super().__init__()
            self.init_cfg = init_cfg

    class Conv(nn.Module):
        def __init__(self, inside, outside, size, padding=0):
            super().__init__()
            self.conv = nn.Conv2d(inside, outside, size, padding=padding)

        def forward(self, x):
            return self.conv(x)

    class FPN(nn.Module):
        def __init__(self, in_channels, out_channels, num_outs):
            super().__init__()
            assert len(in_channels) == num_outs
            self.lateral_convs = nn.ModuleList([Conv(c, out_channels, 1) for c in in_channels])
            self.fpn_convs = nn.ModuleList([Conv(out_channels, out_channels, 3, 1) for _ in in_channels])

        def forward(self, inputs):
            levels = [conv(x) for conv, x in zip(self.lateral_convs, inputs, strict=True)]
            for i in range(len(levels) - 1, 0, -1):
                levels[i - 1] = levels[i - 1] + F.interpolate(levels[i], size=levels[i - 1].shape[2:], mode="nearest")
            return tuple(conv(x) for conv, x in zip(self.fpn_convs, levels, strict=True))

    class ConvNormRelu(nn.Module):
        def __init__(self, inside, outside):
            super().__init__()
            self.conv, self.bn, self.activate = nn.Conv2d(inside, outside, 3, padding=1, bias=False), nn.BatchNorm2d(outside), nn.ReLU()

        def forward(self, x):
            return self.activate(self.bn(self.conv(x)))

    class FPNHead(nn.Module):
        def __init__(self, in_channels, feature_strides, channels, num_classes, align_corners, **_unused):
            super().__init__()
            self.scale_heads = nn.ModuleList()
            for i, stride in enumerate(feature_strides):
                layers = []
                for k in range(max(1, int(math.log2(stride) - math.log2(feature_strides[0])))):
                    layers.append(ConvNormRelu(in_channels[i] if k == 0 else channels, channels))
                    if stride != feature_strides[0]:
                        layers.append(nn.Upsample(scale_factor=2, mode="bilinear", align_corners=align_corners))
                self.scale_heads.append(nn.Sequential(*layers))
            self.conv_seg = nn.Conv2d(channels, num_classes, 1)

        def forward(self, inputs):
            out = self.scale_heads[0](inputs[0])
            for head, x in zip(self.scale_heads[1:], inputs[1:], strict=True):
                out = out + F.interpolate(head(x), size=out.shape[2:], mode="bilinear", align_corners=False)
            return self.conv_seg(out)

    class EncoderDecoder(nn.Module):
        def __init__(self, backbone, decode_head, neck, auxiliary_head=None, init_cfg=None):
            super().__init__()
            self.backbone, self.neck = models.build(backbone), models.build(neck)
            self.decode_head = FPNHead(**{k: v for k, v in decode_head.items() if k != "type"})

    def module(name: str, **content) -> None:
        sys.modules[name] = types.ModuleType(name)
        sys.modules[name].__path__ = []
        for key, value in content.items():
            setattr(sys.modules[name], key, value)

    module("mmengine")
    module("mmengine.model", BaseModule=BaseModule)
    module("mmseg")
    module("mmseg.registry", MODELS=models)
    module("mmseg.models")
    module("mmseg.models.segmentors", EncoderDecoder=EncoderDecoder)
    module("mmseg.models.necks")
    module("mmseg.models.necks.fpn", FPN=FPN)
    sys.modules.setdefault("timm.models.layers", timm.layers)  # its old address


def export(training: Path, weights: Path, out: Path) -> None:
    import numpy as np
    import onnx
    import onnxruntime
    import torch
    from onnx import TensorProto, helper, numpy_helper
    from safetensors.torch import load_file

    sys.path.insert(0, str(training))
    stand_ins()
    from models.diffnet.network import build_diffnet

    network = build_diffnet(load_imagenet_weights=False, regularisation=False)
    state = {}
    for key, value in load_file(str(weights)).items():
        for prefix in ("module.model.encoder.model.", "model.encoder.model.", "module."):
            if key.startswith(prefix):
                key = key[len(prefix):]
                break
        state[key] = value
    missing = network.load_state_dict(state, strict=False).missing_keys
    if missing:
        raise SystemExit(f"The weights do not fit the network: {missing[:5]}")
    network.eval()
    for part in network.modules():
        if hasattr(part, "prepare_fast_inference_cache"):
            part._is_compiling = lambda: True  # the plain formula instead of the graphics-card one

    class Export(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.network = network

        def forward(self, x, dct, qt):
            area, page = self.network({"x": x, "dct": dct, "qtb": qt})
            return torch.sigmoid(area[:, 1] - area[:, 0]), torch.softmax(page, 1)[:, 1]

    model = Export().eval()
    rng = np.random.default_rng(0)
    example = (torch.from_numpy(rng.normal(size=(1, 3, SIDE, SIDE)).astype(np.float32)), torch.from_numpy(rng.integers(0, 21, (1, SIDE, SIDE))),
               torch.from_numpy(rng.integers(1, 64, (1, 1, 8, 8))))
    with torch.no_grad():
        wanted = model(*example)[0].numpy()
    out.parent.mkdir(parents=True, exist_ok=True)
    full = out.with_suffix(".full.onnx")
    torch.onnx.export(model, example, str(full), input_names=["x", "dct", "qt"], output_names=["prob", "page"], opset_version=18, dynamo=False)

    # The numbers are stored with 16 bits and widened when the file is loaded: half the size, the same speed.
    graph = onnx.load(str(full))
    full.unlink()
    widen = []
    for tensor in graph.graph.initializer:
        if tensor.data_type != TensorProto.FLOAT or math.prod(tensor.dims) < 1024:
            continue
        name = tensor.name
        tensor.CopyFrom(numpy_helper.from_array(numpy_helper.to_array(tensor).astype(np.float16), f"{name}_16"))
        widen.append(helper.make_node("Cast", [f"{name}_16"], [name], to=TensorProto.FLOAT))
    for i, node in enumerate(widen):
        graph.graph.node.insert(i, node)
    onnx.save(graph, str(out))

    session = onnxruntime.InferenceSession(str(out), providers=["CPUExecutionProvider"])
    got = session.run(None, dict(zip(("x", "dct", "qt"), (e.numpy() for e in example), strict=True)))[0]
    worst = float(np.abs(got - wanted).max())
    if worst > 0.02:
        raise SystemExit(f"The exported file does not agree with the original network (difference {worst:.3f}).")
    print(f"{out}: {out.stat().st_size / 1e6:.0f} MB, largest difference to the original network {worst:.4f}")


if __name__ == "__main__":
    backend = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", type=Path, default=backend / "models" / "diffnet-download", help="folder for the downloads; may be deleted afterwards")
    parser.add_argument("--out", type=Path, default=backend / "models" / "diffnet.onnx")
    args = parser.parse_args()
    training, weights = fetch(args.work.resolve())
    export(training, weights, args.out.resolve())
