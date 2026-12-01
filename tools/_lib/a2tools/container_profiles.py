"""Observed container profiles; Global 2.0.11 verified against loaded x64 code.

Evidence: docs/runtime-dat-20261111. No memory access is needed by this codec.
Only explicitly supported profiles are considered, not arbitrary version guesses.
"""
import struct
import blake3
from .common import AppError

# 2.0.12 is present in the installed 18 November EXE and verified against
# its manifest, DAT header, decompressed table and exact raw roundtrip.
# 2.0.13: installed EXE version, manifest and full NA table verified 28 November.
PROFILES = ('legacy', '2.0.11', '2.0.12', '2.0.13')

def h64(data):
    return struct.unpack('<Q', blake3.blake3(data).digest()[:8])[0]

def salt(profile):
    if profile == 'legacy':
        return b''
    if profile not in PROFILES:
        raise AppError('Container profile chưa hỗ trợ: ' + profile)
    return blake3.blake3(b'AION2.TableKey.AppVersion' + profile.encode('ascii')).digest()

def root(profile):
    return h64(struct.pack('<Q', 0xCD02190910CE83F6) + salt(profile))

def stream(profile, seed, kind):
    value = root(profile)
    if profile != 'legacy':
        value = h64(struct.pack('<Q', value))
    return blake3.blake3(struct.pack('<QQiI', value, seed, kind, 0)).digest()

def permutation(profile, kind, count):
    result = list(range(count))
    if profile != 'legacy':
        digest = blake3.blake3(struct.pack('<QI', root(profile), kind)).digest()
        for i, byte in zip(range(count-1, 0, -1), digest):
            j = byte % (i+1)
            result[i], result[j] = result[j], result[i]
    return result

def prefix_size(profile):
    if profile == 'legacy':
        return 32
    value = blake3.blake3(struct.pack('<QI', root(profile), 0x54)).digest()[0]
    return (value % 3 + 1) * 16

def decode_fields(data, profile, seed, kind, perm_kind):
    clear = bytes(a ^ b for a, b in zip(data, stream(profile, seed, kind)))
    values = struct.unpack('<' + 'i'*(len(data)//4), clear)
    result = [0]*len(values)
    for slot, value in zip(permutation(profile, perm_kind, len(values)), values):
        result[slot] = value
    return result

def encode_l10n(packed, aligned, raw, profile, seed):
    values = [packed, 2, aligned, raw] if profile == 'legacy' else [2, raw, packed, aligned]
    physical = [values[i] for i in permutation(profile, 0x51, 4)]
    clear = struct.pack('<4i', *physical)
    return bytes(a ^ b for a, b in zip(clear, stream(profile, seed, 3)))
