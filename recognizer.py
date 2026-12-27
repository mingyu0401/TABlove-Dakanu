"""从对战截图的战绩表里读取玩家游戏名（RapidOCR，基于 onnxruntime）。

先用整图 OCR 找到“击败/阵亡/助攻”列的 10 行数字，以它们确定每行名字格的位置，
再逐格识别，因此不受分辨率、HUD 缩放和红蓝队上下顺序影响。
"""
import re
from collections import Counter
from functools import lru_cache

import numpy as np
from PIL import Image, ImageOps

KD_PATTERN = re.compile(r"^\d{1,3}/\d{1,3}/\d{1,3}$")
NOISE_PREFIX = re.compile(r"^[^一-鿿A-Za-z0-9丶]+")
# (放大倍数, 是否灰度加对比度)：同一格子识别多次后投票
VARIANTS = [(3, True), (4, True), (3, False), (4, False)]
# 定位失败时退回固定布局（按 2000x1125 的战绩表位置，其它分辨率按比例缩放）
FALLBACK_ROWS = [341, 378, 416, 453, 491, 674, 712, 749, 787, 824]
FALLBACK_REF = (2000, 1125)
FALLBACK_KD_X = 0.397

@lru_cache(maxsize=1)
def _ocr(threads):
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=threads, inter_op_num_threads=1)


def _clean(text):
    return NOISE_PREFIX.sub("", text.replace(" ", "")).strip()


BASE_FIXES = {"ゝ": "丶", "о": "o"}
_fix_table = str.maketrans(BASE_FIXES)


def set_custom_fixes(fixes):
    """设置用户自定义的单字符修正规则，同字符会覆盖内置规则。"""
    global _fix_table
    custom = {}
    if isinstance(fixes, dict):
        for source, target in fixes.items():
            if isinstance(source, str) and isinstance(target, str):
                if len(source) == 1 and len(target) == 1:
                    custom[source] = target
    _fix_table = str.maketrans({**BASE_FIXES, **custom})


def clean_name(text):
    """去掉游戏名中的空白，并修正形近字符误识别（内置 ゝ→丶、о→o，可自定义）。"""
    return "".join(text.split()).translate(_fix_table)


def _kd_rows(img, engine):
    result, _ = engine(np.array(img))
    rows = []
    for box, text, _score in result or []:
        if KD_PATTERN.match(text.replace(" ", "")):
            xs = [point[0] for point in box]
            ys = [point[1] for point in box]
            rows.append((min(xs), (min(ys) + max(ys)) / 2))
    return sorted(rows, key=lambda row: row[1])


def _cells(img, rows):
    """返回每个名字格的 (x0, y0, x1, y1)。"""
    width, height = img.size
    if len(rows) == 10:
        kd_x = sum(row[0] for row in rows) / len(rows)
        gaps = sorted(rows[i + 1][1] - rows[i][1] for i in range(len(rows) - 1))
        gap = gaps[len(gaps) // 2]
        half = gap * 0.6
        centers = [row[1] for row in rows]
        x0, x1 = kd_x - width * 0.135, kd_x - width * 0.008
    else:
        kd_x = width * FALLBACK_KD_X
        half = height * 0.018
        centers = [FALLBACK_ROWS[i] / FALLBACK_REF[1] * height for i in range(10)]
        x0, x1 = kd_x - width * 0.135, kd_x - width * 0.008
    return [(int(x0), int(cy - half), int(x1), int(cy + half)) for cy in centers]


def _read_cell(img, box, scale, enhance, engine):
    """用指定放大/增强方式识别一个名字格。"""
    crop = img.crop(box)
    if enhance:
        crop = ImageOps.autocontrast(crop.convert("L")).convert("RGB")
    crop = crop.resize((crop.width * scale, crop.height * scale), Image.LANCZOS)
    result, _ = engine(np.array(crop))
    pieces = []
    for piece_box, text, _score in result or []:
        cleaned = _clean(text)
        if cleaned and not cleaned.isdigit():
            pieces.append((piece_box[0][0], cleaned))
    pieces.sort()
    return clean_name("".join(piece for _, piece in pieces))


def recognize(source, on_update=None, *, threads=-1):
    """source 可以是图片路径，也可以是 PIL Image。按截图从上到下返回玩家名列表。

    每识别完一格就投票并回调 on_update(names, index)，让界面能逐行显示、随后修正。
    识别失败的行保留空字符串，保持与截图行号对齐。
    """
    if isinstance(source, Image.Image):
        img = source.convert("RGB")
    else:
        with Image.open(source) as image:
            img = image.convert("RGB")
    engine = _ocr(threads)
    rows = _kd_rows(img, engine)
    boxes = _cells(img, rows)
    votes = [Counter() for _ in boxes]
    names = [""] * len(boxes)
    for scale, enhance in VARIANTS:
        for index, box in enumerate(boxes):
            text = _read_cell(img, box, scale, enhance, engine)
            if text:
                votes[index][text] += 1
            best = votes[index].most_common(1)[0][0] if votes[index] else ""
            if best != names[index]:
                names[index] = best
                if on_update is not None:
                    on_update(list(names), index)
    if not any(names):
        raise RuntimeError("没有从截图里识别到玩家名，请确认截图包含完整对战报告")
    return [clean_name(name) for name in names]
