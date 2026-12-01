"""Strict codecs for observed AION 2 v2 containers and PAK v11 entries.

No game mutation; no key extraction or runtime hook. Unknown layouts fail closed.
"""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
from pathlib import Path
import struct
import blake3
import lz4.block
from Crypto.Cipher import AES
import ooz
from .common import AppError, strict_json
from .container_profiles import PROFILES, decode_fields, encode_l10n, prefix_size

MAX_BYTES = 256 * 1024 * 1024


@dataclass
class Atom:
    text: str
    encoding: str = "utf-8"


@dataclass
class Table:
    namespace: Atom
    entries: list[tuple[Atom, Atom]]


class Reader:
    def __init__(self, data):
        self.data, self.pos = data, 0

    def take(self, count):
        if count < 0 or count > len(self.data) - self.pos:
            raise AppError(f"Dữ liệu bị cắt tại byte {self.pos}")
        value = self.data[self.pos:self.pos + count]
        self.pos += count
        return value

    def i32(self):
        return struct.unpack("<i", self.take(4))[0]

    def atom(self):
        n = self.i32()
        if n == 0:
            return Atom("", "empty")
        length, enc, end = (n, "utf-8", b"\0") if n > 0 else (-n * 2, "utf-16le", b"\0\0")
        raw = self.take(length)
        if not raw.endswith(end):
            raise AppError("FString thiếu ký tự kết thúc")
        value = raw[:-len(end)].decode(enc, errors="strict")
        if "\0" in value:
            raise AppError("FString chứa NUL bên trong")
        return Atom(value, enc)


def parse_table(raw: bytes) -> Table:
    if len(raw) > MAX_BYTES:
        raise AppError("Bảng vượt giới hạn 256 MiB")
    r = Reader(raw)
    if r.i32() != 1:
        raise AppError("Chỉ hỗ trợ bảng raw version 1")
    namespace = r.atom()
    if namespace.text != "AION2":
        raise AppError("Namespace không phải AION2")
    count = r.i32()
    if not 0 <= count <= min(1000000, len(raw) // 8):
        raise AppError("Số lượng chuỗi không hợp lệ")
    entries, seen = [], set()
    for _ in range(count):
        key, value = r.atom(), r.atom()
        if not key.text or key.text in seen:
            raise AppError(f"ID rỗng hoặc trùng: {key.text}")
        seen.add(key.text)
        entries.append((key, value))
    if r.take(len(raw) - r.pos) != bytes(4):
        raise AppError("Phần kết thúc bảng không khớp 4 byte zero")
    return Table(namespace, entries)


def atom_bytes(atom: Atom):
    if "\0" in atom.text:
        raise AppError("Chuỗi chứa NUL")
    if atom.encoding == "empty":
        if atom.text:
            raise AppError("Encoding empty nhưng chuỗi không rỗng")
        return bytes(4)
    if atom.encoding not in ("utf-8", "utf-16le"):
        raise AppError("Encoding chưa hỗ trợ")
    end = b"\0" if atom.encoding == "utf-8" else b"\0\0"
    data = atom.text.encode(atom.encoding, errors="strict") + end
    size = len(data) if atom.encoding == "utf-8" else -(len(data) // 2)
    return struct.pack("<i", size) + data


def build_table(table: Table):
    out = [struct.pack("<i", 1), atom_bytes(table.namespace), struct.pack("<i", len(table.entries))]
    for key, value in table.entries:
        out.extend((atom_bytes(key), atom_bytes(value)))
    out.append(bytes(4))
    result = b"".join(out)
    if parse_table(result) != table:
        raise AppError("Kiểm tra ghi/đọc bảng không khớp")
    return result


def h64(value):
    return struct.unpack("<Q", blake3.blake3(value).digest()[:8])[0]


def locale_seed(locale):
    return h64(f"L10NString_{locale}".encode("ascii"))


def header_stream(locale):
    root = h64(struct.pack("<Q", 0xCD02190910CE83F6))
    return blake3.blake3(struct.pack("<QQiI", root, locale_seed(locale), 3, 0)).digest()


def container_profile(dat: bytes, locale: str):
    if len(dat) < 52 or len(dat) > MAX_BYTES or struct.unpack_from("<I", dat)[0] != 2:
        raise AppError("Không phải container v2 hoặc kích thước vượt giới hạn")
    matches = []
    for profile in PROFILES:
        values = decode_fields(dat[4:20], profile, locale_seed(locale), 3, 0x51)
        packed, etype, aligned, raw = values if profile == 'legacy' else (values[2], values[0], values[3], values[1])
        if etype == 2 and aligned == len(dat)-20 and not aligned % 16 and 0 < packed <= aligned-prefix_size(profile) and 0 < raw <= MAX_BYTES:
            matches.append((profile, (packed, etype, aligned, raw)))
    if len(matches) != 1:
        raise AppError(f"Header không hợp lệ hoặc mơ hồ với {locale}; kiểm tra locale và phiên bản định dạng")
    return matches[0]


def container_header(dat: bytes, locale: str):
    return container_profile(dat, locale)[1]


def load_key(path: Path, locale: str) -> bytes:
    values = strict_json(path.read_text(encoding="utf-8-sig"))
    encoded = values.get(locale, values.get(str(locale_seed(locale))))
    if not isinstance(encoded, str):
        raise AppError(f"File khóa không có mục {locale} hoặc seed tương ứng")
    key = bytes.fromhex(encoded)
    if len(key) != 32:
        raise AppError("Khóa container phải có 32 byte")
    return key


def decrypt(dat, locale, key):
    profile, (packed, _, aligned, raw_size) = container_profile(dat, locale)
    if key is None:
        raise AppError(f"Cần khóa container {locale}. Chưa giải mã được phần chữ; không phải lỗi PAK.")
    if len(key) != 32:
        raise AppError("Khóa AES phải có 32 byte")
    body = AES.new(key, AES.MODE_ECB).decrypt(dat[20:20 + aligned])
    size = prefix_size(profile)
    raw = lz4.block.decompress(body[size:size + packed], uncompressed_size=raw_size)
    if len(raw) != raw_size:
        raise AppError("Sai kích thước LZ4 sau giải mã")
    table = parse_table(raw)
    return table, body[:size], raw


def encrypt(table, locale, key, prefix, profile='legacy'):
    if key is None or len(key) != 32 or len(prefix) != prefix_size(profile):
        raise AppError("Cần khóa đúng và prefix 32 byte của nguồn đích")
    raw = build_table(table)
    packed = lz4.block.compress(raw, mode="high_compression", store_size=False)
    body = prefix + packed
    body += bytes(-len(body) % 16)
    header = encode_l10n(len(packed), len(body), len(raw), profile, locale_seed(locale))
    result = struct.pack("<I", 2) + header + AES.new(key, AES.MODE_ECB).encrypt(body)
    check, check_prefix, check_raw = decrypt(result, locale, key)
    if check != table or check_prefix != prefix or check_raw != raw:
        raise AppError("Container build không qua kiểm tra đọc lại")
    return result


def extract_pak(path: Path) -> bytes:
    from .pak import PakArchive
    archive = PakArchive(path)
    return archive.read(archive.find_leaf("L10NString.dat"))


def read_source(path: Path, locale: str, key=None):
    dat = extract_pak(path) if path.suffix.lower() == ".pak" else path.read_bytes()
    if len(dat) >= 4 and struct.unpack_from("<I", dat)[0] == 1:
        return parse_table(dat), None, dat, None
    table, prefix, raw = decrypt(dat, locale, key)
    return table, prefix, raw, dat
