"""Get the optional tampering detector (TruFor) and turn it into one ONNX file VERIX can run without PyTorch.

    python -m venv trufor-env
    trufor-env/bin/pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
    trufor-env/bin/pip install onnx onnxscript onnxruntime yacs timm pyyaml numpy
    trufor-env/bin/python scripts/forensics/export_detector.py --out models/trufor.onnx
    then set VERIX_TAMPER_MODEL=models/trufor.onnx

TruFor: Guillaro, Cozzolino, Sud, Dufour, Verdoliva, "TruFor: Leveraging All-Round Clues for Trustworthy Image Forgery
Detection and Localization", CVPR 2023. (c) GRIP-UNINA. LICENCE: informational and NONPROFIT use only. That is why VERIX does
not ship it: do not enable it in a paid or commercial service. Needs about 3 GB of memory.
"""

import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO, COMMIT = "https://github.com/grip-unina/TruFor", "ae54475df6f41a491d7615100feb19263dec13f7"
WEIGHTS = "https://www.grip.unina.it/download/prog/TruFor/TruFor_weights.zip"
WEIGHTS_MD5 = "7bee48f3476c75616c3c5721ab256ff8"  # published in the repository's README


def fetch(folder: Path) -> Path:
    code = folder / "TruFor"
    if not code.exists():
        subprocess.run(["git", "init", "-q", str(code)], check=True)
        subprocess.run(["git", "-C", str(code), "fetch", "-q", "--depth", "1", REPO, COMMIT], check=True)
        subprocess.run(["git", "-C", str(code), "checkout", "-q", "FETCH_HEAD"], check=True)
    inner = code / "test_docker"
    if not (inner / "weights" / "trufor.pth.tar").exists():
        print("downloading the weights (261 MB)")
        archive = folder / "weights.zip"
        urllib.request.urlretrieve(WEIGHTS, archive)
        if hashlib.md5(archive.read_bytes()).hexdigest() != WEIGHTS_MD5:
            raise SystemExit("the downloaded weights do not have the published checksum")
        with zipfile.ZipFile(archive) as z:
            z.extract("weights/trufor.pth.tar", inner)
    return inner


def export(inner: Path, out: Path) -> None:
    import numpy as np
    import onnxruntime
    import torch

    os.chdir(inner / "src")
    sys.path.insert(0, str(inner / "src"))
    from config import _C as config
    from models.cmx.builder_np_conf import myEncoderDecoder

    config.defrost()
    config.merge_from_file("trufor.yaml")
    config.freeze()
    network = myEncoderDecoder(cfg=config)
    # weights_only=False: the file holds more than tensors. It comes from the authors and its checksum was checked above.
    network.load_state_dict(torch.load(inner / "weights" / "trufor.pth.tar", map_location="cpu", weights_only=False)["state_dict"])
    network.eval()

    class Map(torch.nn.Module):
        """Only the localisation map: the page score is of no use on documents (see docs/forensics.md)."""

        def __init__(self) -> None:
            super().__init__()
            self.network = network

        def forward(self, rgb):
            return torch.softmax(self.network(rgb)[0], dim=1)[:, 1]

    model = Map().eval()
    out.parent.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(
        model, (torch.rand(1, 3, 256, 320),), str(out), input_names=["rgb"], output_names=["map"], opset_version=17, dynamo=False,
        dynamic_axes={"rgb": {2: "height", 3: "width"}, "map": {1: "height", 2: "width"}},
    )
    session = onnxruntime.InferenceSession(str(out), providers=["CPUExecutionProvider"])
    for size in ((256, 320), (416, 288), (333, 501)):  # sizes other than the traced one must agree too
        sample = torch.rand(1, 3, *size)
        with torch.no_grad():
            expected = model(sample).numpy()
        gap = float(np.abs(session.run(None, {"rgb": sample.numpy()})[0] - expected).max())
        print(f"{size}: largest difference from PyTorch {gap:.5f}")
        if gap > 0.02:
            raise SystemExit("the exported model does not behave like the original")
    print(f"saved {out} ({out.stat().st_size / 1e6:.0f} MB), sha256 {hashlib.sha256(out.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path(tempfile.gettempdir()) / "verix-trufor")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    export(fetch(args.cache.resolve()), args.out.resolve())
