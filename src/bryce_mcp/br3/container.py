"""Lossless container and resource index for Bryce 3D 3.0 CCmF files."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from struct import Struct

_HEADER_SIZE = 0x290
_HEADER_FIELDS = Struct(">10I")
_RECORD = Struct(">3I")
_TABLE_HEADER = Struct(">8I")
_PAIR = Struct(">2I")


class FormatError(ValueError):
    """Invalid or unsupported Bryce 3D 3.0 scene structure."""


@dataclass(frozen=True, slots=True)
class Header:
    raw: bytes
    directory_bytes: int
    first_page: int
    capacity: int
    entry_count: int
    page_capacity: int

    @classmethod
    def parse(cls, raw: bytes) -> "Header":
        if len(raw) != _HEADER_SIZE or not raw.startswith(b"CCmF - Universal - Axiom"):
            raise FormatError("missing Bryce CCmF/Axiom header")
        if b"(vers. 5)" not in raw[:0x200] or not raw.startswith(b"Resource Composite File\0", 0x200):
            raise FormatError("unsupported Axiom composite header")
        _, directory_bytes, first_page, _, _, _, capacity, count, page_capacity, _ = (
            _HEADER_FIELDS.unpack_from(raw, 0x248)
        )
        if not 16 < count <= capacity or not page_capacity or directory_bytes != capacity * _RECORD.size:
            raise FormatError("invalid directory size or entry count")
        return cls(raw, directory_bytes, first_page, capacity, count, page_capacity)


@dataclass(frozen=True, slots=True)
class DirectoryEntry:
    flags: int
    length: int
    offset: int


@dataclass(frozen=True, slots=True)
class DirectoryPage:
    offset: int
    next_offset: int
    first_index: int
    entry_count: int


@dataclass(frozen=True, slots=True)
class Block:
    offset: int
    next_offset: int
    payload: bytes


@dataclass(frozen=True, slots=True)
class Gap:
    offset: int
    data: bytes


@dataclass(frozen=True, slots=True)
class Resource:
    id: int
    auxiliary_id: int
    name: str
    opaque_word: int
    raw: bytes


@dataclass(frozen=True, slots=True)
class ResourceClass:
    name: str
    table_id: int
    header_id: int
    resources: tuple[Resource, ...]
    raw: bytes


def _text(raw: bytes) -> str:
    # Keep unknown single-byte encodings reversible via the raw record.
    return raw.split(b"\0", 1)[0].decode("latin-1")


def _read_table(payload_at: Callable[[int], bytes | None], entry_count: int,
                table_id: int, header_id: int, expected_size: int) -> tuple[int, bytes, int, int]:
    if not all(0 < n < entry_count for n in (table_id, header_id)):
        raise FormatError(f"invalid table slots {table_id}/{header_id}")
    table = payload_at(table_id)
    head = payload_at(header_id)
    if table is None or head is None or len(head) != _TABLE_HEADER.size:
        raise FormatError(f"missing or invalid table header in slot {header_id}")
    size, capacity, name_width, count, *_ = _TABLE_HEADER.unpack(head)
    if size != expected_size or not 0 < name_width <= (16 if size == 32 else size - 12):
        raise FormatError(f"unsupported table record layout in slot {header_id}")
    if count > capacity or size * capacity != len(table):
        raise FormatError(f"invalid record counts in slot {header_id}")
    return name_width, table, size, count


def _read_classes(payload_at: Callable[[int], bytes | None], entry_count: int) -> tuple[ResourceClass, ...]:
    _, table, size, count = _read_table(payload_at, entry_count, 16, 17, 32)
    classes = []
    for i in range(count):
        record = table[i * size:(i + 1) * size]
        table_id, header_id = _PAIR.unpack_from(record, 16)
        name_width, names, name_size, name_count = _read_table(payload_at, entry_count, table_id, header_id, 60)
        resources = []
        for j in range(name_count):
            name_record = names[j * name_size:(j + 1) * name_size]
            opaque, entry_id, auxiliary_id = _RECORD.unpack_from(name_record)
            if not all(0 < n < entry_count for n in (entry_id, auxiliary_id)):
                raise FormatError(f"invalid instance slots {entry_id}/{auxiliary_id} in table {table_id}")
            resources.append(Resource(entry_id, auxiliary_id, _text(name_record[12:12 + name_width]), opaque, name_record))
        classes.append(ResourceClass(_text(record[:16]), table_id, header_id, tuple(resources), record))
    return tuple(classes)


@dataclass(slots=True)
class Scene:
    header: Header
    pages: tuple[DirectoryPage, ...]
    entries: tuple[DirectoryEntry, ...]
    blocks: dict[int, Block]  # Physical offset -> envelope and payload.
    gaps: tuple[Gap, ...]
    file_size: int

    def block(self, entry_id: int) -> Block | None:
        return self.blocks.get(self.entries[entry_id].offset)

    def classes(self) -> tuple[ResourceClass, ...]:
        """Interpret slots 16/17 and their per-class name table references."""
        def payload_at(entry_id: int) -> bytes | None:
            block = self.block(entry_id)
            return block.payload if block is not None else None

        return _read_classes(payload_at, self.header.entry_count)

    def to_bytes(self) -> bytes:
        """Serialize the original layout, including byte-for-byte opaque data."""
        if len(self.entries) != self.header.capacity:
            raise FormatError("cannot change the directory capacity in a fixed layout")
        for entry in self.entries:
            if entry.offset and (entry.offset not in self.blocks or len(self.blocks[entry.offset].payload) != entry.length):
                raise FormatError(f"slot at 0x{entry.offset:x} does not match its block length")
        out = bytearray(self.file_size)
        out[:_HEADER_SIZE] = self.header.raw
        for page in self.pages:
            size = page.entry_count * _RECORD.size
            _RECORD.pack_into(out, page.offset, size + _RECORD.size, size, page.next_offset)
            for i in range(page.entry_count):
                entry = self.entries[page.first_index + i]
                _RECORD.pack_into(out, page.offset + (i + 1) * _RECORD.size, entry.flags, entry.length, entry.offset)
        for block in self.blocks.values():
            size = len(block.payload)
            _RECORD.pack_into(out, block.offset, size + _RECORD.size, size, block.next_offset)
            start = block.offset + _RECORD.size
            out[start:start + size] = block.payload
        for gap in self.gaps:
            out[gap.offset:gap.offset + len(gap.data)] = gap.data
        return bytes(out)

    def write(self, path: str | Path) -> None:
        Path(path).write_bytes(self.to_bytes())


def parse(data: bytes) -> Scene:
    """Parse an observed Axiom v5 layout; reject out-of-bounds or overlapping blocks."""
    header = Header.parse(data[:_HEADER_SIZE])
    pages = []
    entries = []
    spans = [(0, _HEADER_SIZE)]
    seen = set()
    offset = header.first_page
    while offset:
        if offset in seen:
            raise FormatError(f"directory page cycle at 0x{offset:x}")
        seen.add(offset)
        span, length, next_offset = _read_envelope(data, offset)
        page_count = header.page_capacity
        if length != page_count * _RECORD.size or len(entries) + page_count > header.capacity:
            raise FormatError(f"directory page at 0x{offset:x} has the wrong size")
        pages.append(DirectoryPage(offset, next_offset, len(entries), page_count))
        start = offset + _RECORD.size
        entries.extend(DirectoryEntry(*words) for words in _RECORD.iter_unpack(memoryview(data)[start:offset + span]))
        spans.append((offset, offset + span))
        offset = next_offset
    if len(entries) != header.capacity:
        raise FormatError("directory chain does not match capacity")

    blocks: dict[int, Block] = {}
    for i, entry in enumerate(entries):
        if not entry.offset and not entry.length:
            continue
        if not entry.offset or not entry.length:
            raise FormatError(f"incomplete block locator in slot {i}")
        if entry.offset not in blocks:
            span, length, next_offset = _read_envelope(data, entry.offset)
            if next_offset:
                raise FormatError(f"unsupported chained resource block in slot {i}")
            start = entry.offset + _RECORD.size
            blocks[entry.offset] = Block(entry.offset, next_offset, data[start:entry.offset + span])
            spans.append((entry.offset, entry.offset + span))
        if entry.length != len(blocks[entry.offset].payload):
            raise FormatError(f"directory and envelope lengths disagree in slot {i}")

    gaps = []
    end = 0
    for start, stop in sorted(spans):
        if start < end:
            raise FormatError(f"overlapping CCmF blocks at 0x{start:x}")
        if start > end:
            gaps.append(Gap(end, data[end:start]))
        end = stop
    if end < len(data):
        gaps.append(Gap(end, data[end:]))
    return Scene(header, tuple(pages), tuple(entries), blocks, tuple(gaps), len(data))


def _read_envelope(data: bytes, offset: int) -> tuple[int, int, int]:
    if offset < _HEADER_SIZE or offset + _RECORD.size > len(data):
        raise FormatError(f"block header at 0x{offset:x} is outside the file")
    span, length, next_offset = _RECORD.unpack_from(data, offset)
    if span != length + _RECORD.size or offset + span > len(data):
        raise FormatError(f"invalid block envelope at 0x{offset:x}")
    return span, length, next_offset


def load(path: str | Path) -> Scene:
    return parse(Path(path).read_bytes())
