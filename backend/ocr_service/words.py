"""PaddleOCR returns text LINES with a box; VERIX reads WORDS with boxes. This turns one into the other (numpy only)."""

MAX_WORDS = 5000
MAX_WORD_CHARS = 200


def lines_to_words(lines, scale: float, width: int, height: int) -> list[dict]:
    """`lines`: (text, score, (x0, y0, x1, y1)) in the coordinates of the image that was read, `scale` = that image's size
    over the original's (<= 1 when it was shrunk). Returns {"text", "conf", "bbox"} words in ORIGINAL coordinates, clipped
    to the page. A line is split at spaces and its box shared out by character count (a rough but stable estimate: VERIX
    only needs the words' order and approximate columns)."""
    words: list[dict] = []
    for text, score, box in lines:
        tokens = str(text).split()
        if not tokens:
            continue
        x0, y0, x1, y1 = (float(v) / scale for v in box)
        x0, x1 = max(0.0, min(x0, width)), max(0.0, min(x1, width))
        y0, y1 = max(0.0, min(y0, height)), max(0.0, min(y1, height))
        if x1 <= x0 or y1 <= y0:
            continue
        total = sum(len(t) for t in tokens) + len(tokens) - 1
        used = 0
        conf = max(0.0, min(1.0, float(score)))
        for token in tokens:
            a = x0 + (x1 - x0) * used / total
            b = x0 + (x1 - x0) * (used + len(token)) / total
            used += len(token) + 1
            words.append({"text": token[:MAX_WORD_CHARS], "conf": round(conf, 4), "bbox": [round(a), round(y0), round(b), round(y1)]})
            if len(words) >= MAX_WORDS:
                return words
    return words
