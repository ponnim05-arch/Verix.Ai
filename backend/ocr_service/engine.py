"""The two engines the service can run, chosen by OCR_ENGINE: `paddle` (default, needs about 2 GB) or `rapid` (the same
PP-OCR family on ONNX Runtime, small enough for a 512 MB host). Imported lazily: the service's tests (and VERIX itself)
never need either package installed."""

import os


class PaddleEngine:
    """Callable: BGR image -> iterable of (text, score, (x0, y0, x1, y1))."""

    def __init__(self) -> None:
        # VERIX sets OMP_THREAD_LIMIT=1 for Tesseract; with it set PaddleOCR's recogniser returns garbage characters
        # (measured), so this process must not carry it.
        os.environ.pop("OMP_THREAD_LIMIT", None)
        from paddleocr import PaddleOCR

        self._ocr = PaddleOCR(use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False)

    def __call__(self, image):
        for page in self._ocr.predict(image):
            yield from zip(page["rec_texts"], page["rec_scores"], (tuple(int(v) for v in b) for b in page["rec_boxes"]))


# The long side RapidOCR reads at, and the detector's. Memory and time grow with them. Measured on a 2339 px page: the
# defaults peaked at 788 MB; these gave the same VERIX accuracy as 1200 px with 417 MB against 482 MB under a 512 MB limit.
RAPID_MAX_SIDE = 1000


class RapidEngine:
    """Callable: BGR image -> iterable of (text, score, (x0, y0, x1, y1)), boxes in the given image's coordinates."""

    def __init__(self) -> None:
        from rapidocr import RapidOCR

        # one thread, no memory arena, one line recognised at a time, no rotation classifier: each keeps the peak low
        self._ocr = RapidOCR(params={
            "EngineConfig.onnxruntime.intra_op_num_threads": 1,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            "EngineConfig.onnxruntime.enable_cpu_mem_arena": False,
            "Global.max_side_len": RAPID_MAX_SIDE,
            "Global.use_cls": False,
            "Det.limit_type": "max",
            "Det.limit_side_len": 960,
            "Global.log_level": "error",
            "Rec.rec_batch_num": 1,
        })

    def __call__(self, image):
        out = self._ocr(image)
        if out.boxes is None:
            return
        for corners, text, score in zip(out.boxes, out.txts, out.scores):
            xs, ys = [float(x) for x, _ in corners], [float(y) for _, y in corners]
            yield text, float(score), (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys)))


def load_engine():
    name = os.environ.get("OCR_ENGINE") or "paddle"
    if name == "paddle":
        return PaddleEngine()
    if name == "rapid":
        return RapidEngine()
    raise RuntimeError("OCR_ENGINE must be 'paddle' or 'rapid'")
