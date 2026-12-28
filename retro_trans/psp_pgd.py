"""Bounded PGD v1 archive access for the Z2 music tool.

The fixed-key PGD format uses AES-CMAC authentication and an AES-derived
counter stream. Format references: PPSSPP ext/libkirk/amctrl.c (tpu),
kirk_engine.c (Draan and contributors). No title keys or game bytes are stored.
Only key-index 1 / DRM-type 1 containers are supported; other variants fail closed.
"""
from collections import OrderedDict
import hmac
import struct

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.cmac import CMAC

from .core import check_cancel
from .mx_bgm import require

MAC_KEY = bytes.fromhex('12468d7e1c42209bba5426835eb03303')
HEADER_KEY = bytes.fromhex('c43bb6d653ee67493ea95fbc0ced6f8a')
STREAM_KEY = bytes.fromhex('9c9b1372f8c640cf1c62f5d592ddb582')
MAC_MASK = bytes.fromhex('e350ed1d910a1fd029bb1c3ef34077fb')
HEADER_MASK = bytes.fromhex('678d7fa32a9ca0d1508ad8385e4b017e')
STREAM_MASK = bytes.fromhex('135fa47cab395ba476b8cca98f3a0445')
FIXED_KEYS = (bytes.fromhex('ede25d2dbbf812e53c5c5932fae3e243'),
              bytes.fromhex('2774fbeba4a001d702569e338c195783'))


def xor(a, b):
    require(len(a) == len(b), 'Invalid PGD cipher extent.')
    return bytes(x ^ y for x, y in zip(a, b))


def aes(key, data, *, encrypt=False, iv=bytes(16)):
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    operation = cipher.encryptor() if encrypt else cipher.decryptor()
    return operation.update(data) + operation.finalize()


def mac(data, version_key=None):
    digest = CMAC(algorithms.AES(MAC_KEY))
    digest.update(data)
    result = xor(digest.finalize(), MAC_MASK)
    return result if version_key is None else aes(MAC_KEY, xor(result, version_key), encrypt=True)


def crypt(data, data_key, version_key, offset=0):
    require(offset >= 0 and offset % 16 == 0 and len(data) % 16 == 0
            and offset + len(data) < 2**32, 'Invalid PGD stream extent.')
    prefix = xor(aes(HEADER_KEY, xor(xor(data_key, version_key), HEADER_MASK)), STREAM_MASK)[:12]
    first = offset // 16 + 1
    counters = b''.join(prefix + struct.pack('<I', n) for n in range(first, first + len(data)//16))
    iv = bytes(16) if first == 1 else prefix + struct.pack('<I', first-1)
    return xor(data, aes(STREAM_KEY, counters, iv=iv))


class Archive:
    """Authenticate metadata immediately and each data block before returning it."""
    def __init__(self, read, extent, cancel=None):
        self.raw, self.extent, self.cancel = read, extent, cancel
        self.cache = OrderedDict()
        require(144 <= extent.size <= 512*1024*1024, 'Unsupported Z2 PGD archive size.')
        h = self.raw(extent.offset, 144)
        require(h[:16] == b'\x00PGD'+struct.pack('<III', 1, 1, 0), 'Unsupported Z2 PGD header.')
        self.fixed = next((k for k in FIXED_KEYS if hmac.compare_digest(mac(h[:128], k), h[128:144])), None)
        require(self.fixed is not None, 'Z2 archive header integrity check failed.')
        self.version_key = xor(mac(h[:112]), aes(MAC_KEY, h[112:128]))
        descriptor = crypt(h[48:96], h[16:32], self.version_key)
        self.data_key = descriptor[:16]
        self.size, self.block_size, self.offset = struct.unpack_from('<III', descriptor, 20)
        require(self.offset == 144 and self.block_size == 1024 and 0 < self.size <= 256*1024*1024,
                'Unsupported Z2 PGD data layout.')
        self.aligned = (self.size+15)//16*16
        self.count = (self.aligned+self.block_size-1)//self.block_size
        self.table_offset = self.offset+self.aligned
        require(self.table_offset+self.count*16 == extent.size, 'Truncated or oversized Z2 PGD archive.')
        self.table = self.raw(extent.offset+self.table_offset, self.count*16)
        require(hmac.compare_digest(mac(self.table, self.version_key), h[96:112]),
                'Z2 archive block-table integrity check failed.')
        self.header = h

    def block(self, index):
        check_cancel(self.cancel)
        require(0 <= index < self.count, 'Invalid Z2 archive block.')
        if index not in self.cache:
            pos = index*self.block_size
            encrypted = self.raw(self.extent.offset+self.offset+pos, min(self.block_size, self.aligned-pos))
            require(hmac.compare_digest(mac(encrypted, self.version_key), self.table[index*16:index*16+16]),
                    'Z2 music archive data integrity check failed.')
            self.cache[index] = crypt(encrypted, self.data_key, self.version_key, pos)
            if len(self.cache) > 128:
                self.cache.popitem(last=False)
        self.cache.move_to_end(index)
        return self.cache[index]

    def read(self, offset, size):
        require(0 <= offset <= self.size and 0 <= size <= min(32*1024*1024, self.size-offset),
                'Read exceeds the Z2 music archive.')
        result = bytearray()
        while size:
            index, inside = divmod(offset, self.block_size)
            data = self.block(index)[inside:inside+size]
            require(data, 'Truncated Z2 archive block.')
            result.extend(data)
            offset += len(data); size -= len(data)
        return bytes(result)

    def changes(self, offset, replacement):
        """Return three bounded ISO edits: affected cipher blocks, table, header."""
        require(replacement and 0 <= offset < self.size and len(replacement) <= self.size-offset,
                'Replacement exceeds the Z2 music archive.')
        first = offset//self.block_size
        last = (offset+len(replacement)-1)//self.block_size
        table = bytearray(self.table)
        encrypted = bytearray()
        for index in range(first, last+1):
            check_cancel(self.cancel)
            pos = index*self.block_size
            data = bytearray(self.block(index))
            lo, hi = max(offset, pos), min(offset+len(replacement), pos+len(data))
            data[lo-pos:hi-pos] = replacement[lo-offset:hi-offset]
            encoded = crypt(bytes(data), self.data_key, self.version_key, pos)
            encrypted.extend(encoded)
            table[index*16:index*16+16] = mac(encoded, self.version_key)
        header = bytearray(self.header)
        header[96:112] = mac(bytes(table), self.version_key)
        header[112:128] = mac(bytes(header[:112]), self.version_key)
        header[128:144] = mac(bytes(header[:128]), self.fixed)
        base = self.extent.offset
        return ((base+self.offset+first*self.block_size, bytes(encrypted)),
                (base+self.table_offset, bytes(table)), (base, bytes(header)))
