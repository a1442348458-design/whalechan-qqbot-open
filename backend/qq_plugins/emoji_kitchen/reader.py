"""arnav-kr/emoji-kitchen EKBF v1 的只读 Python 实现。"""

import struct
from pathlib import Path


class KitchenReader:
    def __init__(self, path: Path):
        self._data = path.read_bytes()
        if self._data[:4] != b"EKBF" or struct.unpack_from("<H", self._data, 4)[0] != 1:
            raise ValueError("不支持的 Emoji Kitchen 数据文件")
        self._canonical_count, self._alias_count, self._date_count = struct.unpack_from("<HHH", self._data, 6)
        self._canonical_start = 12
        self._alias_start = self._canonical_start + self._canonical_count * 4
        self._date_start = self._alias_start + self._alias_count * 8
        self._matrix_start = self._date_start + self._date_count * 4
        matrix_size = self._canonical_count * (self._canonical_count + 1) // 2
        self._strings_start = (self._matrix_start + matrix_size * 2 + 3) & ~3
        table = self._data[self._strings_start:]
        self._canonical = [self._string(table, struct.unpack_from("<I", self._data, self._canonical_start + i * 4)[0]) for i in range(self._canonical_count)]
        self._ids = {value: index for index, value in enumerate(self._canonical)}
        for i in range(self._alias_count):
            start = self._alias_start + i * 8
            alias, target = struct.unpack_from("<II", self._data, start)
            self._ids[self._string(table, alias)] = target

    @staticmethod
    def _string(table: bytes, offset: int) -> str:
        end = table.find(b"\0", offset)
        return table[offset:end].decode("ascii")

    @staticmethod
    def codepoint(value: str) -> str:
        return "-".join(f"{ord(char):x}" for char in value if ord(char) != 0xFE0F)

    @staticmethod
    def _position(row: int, col: int) -> int:
        if row < col:
            row, col = col, row
        return row * (row + 1) // 2 + col

    def lookup(self, left: str, right: str) -> tuple[str, str, str] | None:
        left_id = self._ids.get(self.codepoint(left))
        right_id = self._ids.get(self.codepoint(right))
        if left_id is None or right_id is None:
            return None
        value = struct.unpack_from("<h", self._data, self._matrix_start + self._position(left_id, right_id) * 2)[0]
        if not value:
            return None
        date = f"{struct.unpack_from('<I', self._data, self._date_start + (abs(value) - 1) * 4)[0]:08d}"
        row, col = max(left_id, right_id), min(left_id, right_id)
        primary, other = (self._canonical[row], self._canonical[col]) if value > 0 else (self._canonical[col], self._canonical[row])
        return primary, other, date
