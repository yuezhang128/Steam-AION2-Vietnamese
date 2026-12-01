from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import uuid
from datetime import datetime, timezone


class AppError(ValueError):
    """A reported, actionable validation failure; never silently continued."""


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_hash(path: Path) -> str | None:
    if not path.exists():
        return None
    if not path.is_file():
        raise AppError(f"Không phải file: {path}")
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def canonical(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def strict_json(data):
    def unique(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise AppError(f"JSON có khóa trùng: {key}")
            out[key] = value
        return out
    return json.loads(data, object_pairs_hook=unique)


def atomic_write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    try:
        with tmp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException as original:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError as cleanup:
                raise AppError(f"Ghi file thất bại: {original}; file tạm chưa dọn được: {tmp}: {cleanup}") from original
        raise


def write_new(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def safe_path(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or "\\" in relative or ":" in relative or "\0" in relative:
        raise AppError("Đường dẫn không hợp lệ")
    p = PurePosixPath(relative)
    if p.is_absolute() or not p.parts or any(s in (".", "..") or s.endswith((".", " ")) for s in p.parts):
        raise AppError("Đường dẫn vượt thư mục cho phép")
    if str(p) != relative:
        raise AppError("Đường dẫn phải ở dạng chuẩn")
    root = root.absolute()
    result = root.joinpath(*p.parts)
    # Reject junctions/symlinks in every existing ancestor, including root.
    for item in [*result.parents, result]:
        if item.exists() or item.is_symlink():
            st = item.lstat()
            if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
                raise AppError(f"Không thao tác qua symlink/junction: {item}")
    if not result.resolve().is_relative_to(root.resolve()):
        raise AppError("Đường dẫn vượt thư mục gốc")
    return result


def normalize_game_root(path: Path) -> Path:
    path = path.absolute()
    if (path / "Aion2" / "Content" / "Paks").is_dir():
        path = path / "Aion2"
    if not (path / "Content" / "Paks").is_dir():
        raise AppError("Chọn thư mục Aion2 có Content\\Paks")
    safe_path(path, "Content/Paks")
    return path
