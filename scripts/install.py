"""Install one verified skill in a user-level directory. Never activate a backup."""
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid

from bootstrap import ROOT, digest
from pipeline import doctor

ID = 'ahui-hd-upscale'
LEGACY = '阿辉的豆包4k高清放大skill'
MANIFEST = 'MANIFEST.sha256.json'


def identify(folder):
    path = folder / 'SKILL.md'
    if not path.is_file():
        return None
    with path.open(encoding='utf-8-sig', errors='replace') as f:
        header = f.read(16384)
    parts = header.split('\n---', 1)
    if not header.startswith('---\n') or len(parts) != 2:
        return None
    name = re.search(r'''(?m)^name:\s*["']?([^"'\n]+?)["']?[ \t]*$''', parts[0])
    name = name[1].strip().casefold() if name else ''
    if name not in (ID, LEGACY):
        return None
    title = re.search(r'(?m)^# (.+)$', parts[1])
    ver = re.search(r'(?i)\bv?(\d+)\.(\d+)(?:\.(\d+))?', title[1] if title else '')
    if not ver:
        ver = re.search(r'''(?im)^ *version: *["']?v?(\d+)\.(\d+)(?:\.(\d+))?''', parts[0])
    if ver:
        return tuple(map(int, ver.groups('0')))
    if name == LEGACY or (title and title[1].strip() == '阿辉的高清放大 Skill'
                          and (folder / 'assets/legacy-doubao/SKILL.md').is_file()):
        return (1, 0, 0)
    raise ValueError('无法核实已有版本，已保留原目录：' + str(folder))


def linked(path):
    return path.is_symlink() or path.is_junction()


def matches(folder, files):
    if not folder.is_dir():
        return False
    for p in folder.rglob('*'):
        if linked(p) or (p.name.lower() == 'skill.md' and p.parent != folder):
            return False
    return all((folder / key).is_file() and digest(folder / key) == expected
               for key, expected in files.items())


def relocate(source, dest):
    for delay in (0.2, 0.5, 1, 2):
        try:
            return source.rename(dest)
        except PermissionError as exc:
            if getattr(exc, 'winerror', None) not in (5, 32):
                raise
            time.sleep(delay)
    source.rename(dest)


def publish(stage, target, files):
    try:
        relocate(stage, target)
    except PermissionError as exc:
        if getattr(exc, 'winerror', None) not in (5, 32):
            raise
        target.mkdir()
        try:
            # Publish the discovery entry last, once all dependencies are present.
            for key in sorted(files, key=lambda k: k == 'SKILL.md'):
                dest = target / key
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(stage / key, dest)
                if digest(dest) != files[key]:
                    raise ValueError('发布文件校验失败：' + key)
        except BaseException:
            shutil.rmtree(target)
            raise


def install(context, args):
    host = (args.host or ('codex' if os.getenv('CODEX_THREAD_ID') else '')).strip().lower()
    if not host:
        raise ValueError('请由宿主确认身份后传入 --host。')
    if host == 'codex' and not args.skills_dir:
        home = Path(os.getenv('CODEX_HOME') or Path.home() / '.codex')
        root = home / 'skills'
        extra = [Path.home() / '.agents/skills']
    else:
        root = args.skills_dir
        extra = []
    if not root or not root.is_absolute():
        raise ValueError('需要当前宿主确认的用户级技能目录绝对路径 --skills-dir。')
    root = root.resolve()
    roots = {root, *(p.resolve() for p in extra if p.is_dir())}
    if any(ROOT.is_relative_to(p) or p.is_relative_to(ROOT) or p == p.parent or p == Path.home()
           for p in roots):
        raise ValueError('请从技能目录之外的临时解压目录安装，检查目标目录。')
    target = root / ID
    version = identify(ROOT)
    old = {}
    for base in roots:
        if not base.exists():
            continue
        for folder in base.iterdir():
            if folder.is_dir():
                found = identify(folder)
                if found:
                    if linked(folder) or linked(folder / 'SKILL.md'):
                        raise ValueError('相关技能是链接，需通过宿主检查其真实注册位置：' + str(folder))
                    old[folder] = found
    if os.path.lexists(target) and target not in old:
        raise ValueError('目标已被无法识别的文件或目录占用，保持不变：' + str(target))
    if any(v > version for v in old.values()):
        return {'status': 'newer_version_kept', 'changed': False, 'entries': [str(p) for p in old]}

    checks = doctor(context, args.capabilities)
    files = json.loads((ROOT / MANIFEST).read_bytes())['files']
    files[MANIFEST] = digest(ROOT / MANIFEST)
    keep = old.get(target) == version and matches(target, files)
    if keep:
        old.pop(target)
    status = ('deduplicated' if old else 'unchanged') if keep else (
        'repaired' if old.get(target) == version else 'upgraded' if old else 'installed')
    saved = {}
    if not keep or old:
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.ahui-', dir=root.parent) as temp:
            stage = Path(temp) / ID
            if not keep:
                for key in files:
                    dest = stage / key
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(ROOT / key, dest)
                if not matches(stage, files):
                    raise ValueError('新文件校验失败，未替换原技能。')
            try:
                for folder in old:
                    backup = folder.parent.parent / '.ahui-skill-backups'
                    if linked(backup) or any(backup.resolve().is_relative_to(p) for p in roots):
                        raise ValueError('备份目录不可用，未继续安装。')
                    backup.mkdir(exist_ok=True)
                    dest = backup / (ID + '-' + uuid.uuid4().hex[:12])
                    relocate(folder, dest)
                    saved[folder] = dest
                if not keep:
                    publish(stage, target, files)
            except BaseException:
                for folder, dest in reversed(saved.items()):
                    relocate(dest, folder)
                raise
    return {'status': status, 'host': host, 'version': '.'.join(map(str, version)),
            'path': str(target), 'backups': {str(k): str(v) for k, v in saved.items()},
            'platform': checks['platform'], 'delivery_test': checks['delivery_test'],
            'provider_verified_by_agent': checks['provider_verified_by_agent'],
            'registration_check_required': True, 'image_generation_tested': False}
