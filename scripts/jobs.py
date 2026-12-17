"""V2: consume one host edit result, review one candidate, release one verified pair."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from urllib.request import urlopen
import uuid

from PIL import Image, ImageChops, ImageOps, ImageStat

import pipeline as core


def require(condition, message):
    if not condition:
        raise ValueError(message)


def write_record(path, data):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)


def new_job(context, args):
    original = args.original.resolve(strict=True)
    with Image.open(original) as im:
        require(getattr(im, 'n_frames', 1) == 1, '请先选择单张静态图片。')
        im.load()
    job = args.work.resolve() / uuid.uuid4().hex
    job.mkdir(parents=True)
    thread = os.environ.get('CODEX_THREAD_ID')
    prompt_root = context['root']
    if args.mode == 'doubao':
        prompt_root = prompt_root / 'assets/legacy-doubao'
    prompt = prompt_root / 'references/upscale-prompt.txt'
    receipt = {'job': str(job), 'mode': args.mode, 'original': str(original),
               'original_sha256': core.sha(original), 'prompt_sha256': core.sha(prompt),
               'thread': thread, 'started_ns': time.time_ns()}
    write_record(job / 'request.json', receipt)
    (context['state'] / 'requests').mkdir(exist_ok=True)
    with (context['state'] / 'requests' / job.name).open('x', encoding='ascii') as stamp:
        stamp.write(core.sha(job / 'request.json'))
    return {'job': str(job), 'reference': str(original), 'prompt': str(prompt),
            'result_source': 'codex_asset' if thread else 'provider_response'}


def fresh(path, request):
    path = path.resolve(strict=True)
    require(path.is_file() and path.stat().st_mtime_ns >= request['started_ns'],
            '文件早于本次任务或不是本次生图回件。')
    require(not path.samefile(request['original']), '禁止将原图当作生图回件。')
    return path


def response_image(args, request):
    """Read the actual output field, never a separately selected download."""
    response = fresh(args.response, request)
    raw = response.read_bytes()
    value = json.loads(raw.decode('utf-8-sig'))
    if isinstance(value, dict):
        require(not value.get('error') and value.get('success') is not False and
                str(value.get('status', '')).lower() not in
                ('failed', 'error', 'cancelled', 'canceled', 'pending', 'running', 'processing', 'queued'),
                '生成任务未成功完成。')
    parts = args.field.strip('/').split('/')
    require(not any(re.search(r'input|before|original|reference|prompt|source|request|thumbnail|preview', k, re.I)
                    for k in parts), '禁止读取请求或参考图字段。')
    try:
        for key in parts:
            value = value[int(key)] if isinstance(value, list) and key.isdigit() else value[key]
    except (KeyError, IndexError, TypeError):
        raise ValueError('找不到生图输出字段。') from None
    require(isinstance(value, str) and value, '生图回件没有可读取的图片。')
    if value.startswith('https://'):
        with urlopen(value, timeout=90) as stream:
            require(stream.geturl().startswith('https://'), '结果连接不安全。')
            data = stream.read(core.MAX_BYTES + 1)
    elif value.startswith('data:image/') or parts[-1].lower() in ('b64_json', 'base64', 'b64'):
        data = base64.b64decode(value.split(',', 1)[-1], validate=True)
    else:
        require(Path(value).is_absolute(), '不支持的回件格式，禁止替换为本地图。')
        data = fresh(Path(value), request).read_bytes()
    return data, {'response_sha256': hashlib.sha256(raw).hexdigest(), 'field': args.field}


def get_result(args, request):
    if args.tool_file or args.event_id:
        require(not request['thread'] and args.tool_file and args.tool_file.is_absolute()
                and args.event_id and args.event_id.strip() and not args.field,
                '仅限非 Codex 会话的原始工具文件，需提供真实工具事件 ID 和绝对路径。')
        path = fresh(args.tool_file, request)
        return path.read_bytes(), {'tool_file': str(path), 'event_id': args.event_id}
    if request['thread']:
        require(args.asset and not args.response and not args.field, 'Codex 必须直接读取本会话的生图工具原始回件。')
        folder = Path(os.getenv('CODEX_HOME') or Path.home() / '.codex') / 'generated_images' / request['thread']
        path = fresh(args.asset, request)
        require(path.parent == folder.resolve() and re.fullmatch(r'exec-[0-9a-fA-F-]+\.png', path.name),
                '回件不属于本次 Codex 会话的生图输出目录。')
        return path.read_bytes(), {'asset': str(path)}
    require(args.response and args.field and not args.asset, '必须提供宿主真实生图响应及结果字段。')
    return response_image(args, request)


def inspect_pair(original, result):
    with Image.open(original) as before, Image.open(result) as after:
        require(after.format in ('PNG', 'JPEG', 'WEBP', 'TIFF') and getattr(after, 'n_frames', 1) == 1,
                '回件不是支持的单张图片。')
        require(after.width * after.height <= core.MAX_PIXELS, '生图回件超过像素限制。')
        a, b = ImageOps.exif_transpose(before), ImageOps.exif_transpose(after)
        require(abs(a.width * b.height / (b.width * a.height) - 1) <= .005, '生图回件与原图比例不符。')
        if 'A' in a.getbands() or 'transparency' in a.info:
            if a.convert('RGBA').getchannel('A').getextrema()[0] < 255:
                require(b.convert('RGBA').getchannel('A').getextrema()[0] < 255, '原图透明区域已丢失。')
        a, b = a.convert('RGB'), b.convert('RGB')
        for method in (Image.Resampling.LANCZOS, Image.Resampling.BICUBIC,
                       Image.Resampling.BILINEAR, Image.Resampling.NEAREST, Image.Resampling.BOX):
            baseline = a.resize(b.size, method)
            delta = ImageChops.difference(baseline, b)
            require(max(ImageStat.Stat(delta).rms) > 1.0,
                    '回件与原图或普通缩放几乎一致，禁止作为重绘成品。')
            if a.size == b.size:
                break
        return list(b.size)


def process(context, args, job, request):
    require(not (job / 'result.json').exists(), '该任务已经接收回件。')
    data, evidence = get_result(args, request)
    digest = hashlib.sha256(data).hexdigest()
    require(digest != request['original_sha256'], '回件与原图字节相同。')
    size = inspect_pair(request['original'], io.BytesIO(data))
    target = core.dimensions(*size, request['mode'])
    used = context['state'] / 'used-results'
    used.mkdir(exist_ok=True)
    require(not (used / digest).exists(), '该生成图已被其他任务使用。')
    with (used / digest).open('x', encoding='ascii') as stamp:
        stamp.write(job.name)
    result = job / 'redraw.image'
    with result.open('xb') as stream:
        stream.write(data)
    require(core.sha(result) == digest, '写入的生图回件不一致。')
    receipt = {'request_sha256': core.sha(job / 'request.json'), 'result_sha256': digest,
               'evidence': evidence, 'size': size, 'target': target}
    write_record(job / 'result.json', receipt)
    candidate = job / 'review.png'
    info = core.run(context, result, candidate, request['mode'])
    require(list(info['output_size']) == list(target) and core.sha(result) == digest, '放大输入或输出不一致。')
    require(core.sha(request['original']) == request['original_sha256'], '处理期间原图已改变。')
    review = {'result_record_sha256': core.sha(job / 'result.json'), 'candidate_sha256': core.sha(candidate)}
    write_record(job / 'review.json', review)
    with (used / (digest + '.review')).open('x', encoding='ascii') as stamp:
        stamp.write(core.sha(job / 'review.json'))
    return {'candidate': str(candidate), 'redraw': str(result), 'review_sha256': review['candidate_sha256'],
            'delivery_allowed': False}


def check_page(page, original, final_hash, target, folder, name):
    text = page.read_text(encoding='utf-8')
    def payload(key):
        marker = '<script id="' + key + '" type="application/json">'
        require(text.count(marker) == 1, '对比页缺少唯一图片数据。')
        return json.loads(text.split(marker, 1)[1].split('</script>', 1)[0])
    data, link = payload('image-data'), payload('folder-data')
    require(link == {'folderPath': str(folder), 'afterName': name}, '对比页下载目标错误。')
    with Image.open(original) as src:
        im = ImageOps.exif_transpose(src)
        require(data['beforeOriginalSize'] == list(im.size), '对比页原图尺寸不符。')
        im = im.convert('RGBA' if 'A' in im.getbands() or 'transparency' in im.info else 'RGB')
        before = core.image_payload(im.resize(target, Image.Resampling.LANCZOS))
    require(data['before'] == before, '对比页左侧与任务原图不符。')
    actual = base64.b64decode(data['after']['src'].removeprefix('data:image/png;base64,'), validate=True)
    require(hashlib.sha256(actual).hexdigest() == data['after']['sha256'] == final_hash, '成品与对比页不一致。')


def publish_pair(png, page, output, png_hash, page_hash):
    try:
        png.parent.rename(output)
    except PermissionError as exc:
        if getattr(exc, 'winerror', None) != 5:
            raise
        output.mkdir()
        published = []
        try:
            for source in (png, page):
                destination = output / source.name
                with source.open('rb') as src, destination.open('xb') as dst:
                    published.append(destination)
                    shutil.copyfileobj(src, dst)
            require(core.sha(published[0]) == png_hash and
                    core.sha(published[1]) == page_hash, '发布复制校验失败。')
        except Exception:
            for path in published:
                path.unlink()
            output.rmdir()
            raise


def deliver(context, args, job, request):
    output = args.out.resolve()
    require(not output.exists() and not (job / 'delivery.json').exists(), '交付目录或本次交付已存在。')
    result, candidate = job / 'redraw.image', job / 'review.png'
    record = json.loads((job / 'result.json').read_text(encoding='utf-8'))
    review = json.loads((job / 'review.json').read_text(encoding='utf-8'))
    require(core.sha(job / 'request.json') == record['request_sha256'] and
            core.sha(job / 'result.json') == review['result_record_sha256'], '任务记录不一致。')
    used = context['state'] / 'used-results'
    require(core.sha(result) == record['result_sha256'] and
            (used / record['result_sha256']).read_text() == job.name and
            (used / (record['result_sha256'] + '.review')).read_text() == core.sha(job / 'review.json'),
            '生图回件被替换或不属于本任务。')
    require(core.sha(candidate) == review['candidate_sha256'] == args.reviewed, '待交付文件与已审核图片不一致。')
    target = core.dimensions(*record['size'], request['mode'])
    with Image.open(candidate) as im:
        im.load()
        require(im.format == 'PNG' and im.size == target, '成品格式或尺寸不符。')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as staging:
        pair = Path(staging) / 'pair'
        pair.mkdir()
        png, page = pair / '最终成品-高清放大.png', pair / '前后效果对比.html'
        shutil.copyfile(candidate, png)
        require(core.sha(png) == args.reviewed, '交付图片复制不一致。')
        core.preview(context, request['original'], png, page, folder=output)
        check_page(page, request['original'], args.reviewed, target, output, png.name)
        require(core.sha(request['original']) == request['original_sha256'], '原图已变化。')
        page_hash = core.sha(page)
        publish_pair(png, page, output, args.reviewed, page_hash)
    final, html = output / png.name, output / page.name
    require(core.sha(final) == args.reviewed and core.sha(html) == page_hash, '发布后文件校验失败。')
    manifest = {'delivery_allowed': True, 'html': str(html), 'png': str(final),
                'html_sha256': page_hash, 'png_sha256': args.reviewed, 'size': target}
    write_record(job / 'delivery.json', manifest)
    return manifest


def execute(context, args):
    if args.command == 'begin':
        return new_job(context, args)
    job = args.job.resolve(strict=True)
    require((context['state'] / 'requests' / job.name).read_text() == core.sha(job / 'request.json'),
            '本次任务创建记录缺失或已被改动。')
    request = json.loads((job / 'request.json').read_text(encoding='utf-8'))
    require(request['job'] == str(job) and request['thread'] == os.environ.get('CODEX_THREAD_ID'),
            '任务目录或宿主会话不一致。')
    require(core.sha(request['original']) == request['original_sha256'], '任务原图已改变。')
    if args.command == 'process':
        return process(context, args, job, request)
    return deliver(context, args, job, request)
