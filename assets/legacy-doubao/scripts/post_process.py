"""V2 豆包尺寸计算。任务统一使用根目录启动器。"""
from PIL import Image, ImageOps
import math

# 约束来源：火山方舟官方《图片生成 API》文档（2026-10 核实）。
# min_px/max_px 为单张总像素（宽×高）上下限；tiers 为该模型支持的长边档位。
MODELS = {
    'seedream_5.0_pro': {
        'min_px': 921600, 'max_px': 4624220,
        'tiers': {'1K': 1024, '1.5K': 1536, '2K': 2048}, 'auto': '2K',
    },
    'seedream_4.5': {
        'min_px': 3686400, 'max_px': 16777216,
        'tiers': {'2K': 2048, '4K': 4096}, 'auto': '4K',
    },
}
GENERIC = {
    'min_px': None, 'max_px': None,
    'tiers': {'1K': 1024, '2K': 2048, '4K': 4096}, 'auto': '4K',
}


def even(value):
    """取最接近的偶数像素，至少为 2。"""
    n = int(round(value))
    n = max(2, n - (n % 2))
    return n


def calc_size(image_path, model, tier):
    with Image.open(image_path) as im:
        im = ImageOps.exif_transpose(im)
        src_w, src_h = im.size
    spec = MODELS.get(model, GENERIC)
    if tier == 'auto':
        tier = spec['auto']
    if tier not in spec['tiers']:
        # 指定档位模型不支持时，回退到该模型最大档。
        tier = spec['auto']
    long_edge = spec['tiers'][tier]

    ratio = src_w / src_h
    if src_w >= src_h:
        w, h = long_edge, long_edge / ratio
    else:
        w, h = long_edge * ratio, long_edge
    w, h = even(w), even(h)

    area = w * h
    if spec['max_px'] and area > spec['max_px']:
        k = math.sqrt(spec['max_px'] / area)
        w, h = even(w * k), even(h * k)
    if spec['min_px'] and w * h < spec['min_px']:
        k = math.sqrt(spec['min_px'] / (w * h))
        w, h = even(w * k), even(h * k)
    # 偶数取整可能造成少量偏差，逐 2 像素兜底至严格满足约束。
    if spec['max_px']:
        while w * h > spec['max_px']:
            if w >= h:
                w -= 2
            else:
                h -= 2
    if spec['min_px']:
        while w * h < spec['min_px']:
            if w <= h:
                w += 2
            else:
                h += 2

    return {
        'ok': True, 'source_width': src_w, 'source_height': src_h,
        'model': model, 'tier': tier, 'width': w, 'height': h,
        'pixels': w * h, 'long_edge': max(w, h),
    }

if __name__ == "__main__":
    raise SystemExit("V2: use the root launcher: size / begin / process / deliver")
