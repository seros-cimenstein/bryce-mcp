"""Append-only relocation and table editing for the CCmF v5 container."""

from collections import Counter
from pathlib import Path
from struct import Struct

from .container import FormatError, Resource, ResourceClass, _PAIR, _RECORD, _TABLE_HEADER, _read_classes, _read_table, parse

_U32 = Struct(">I")
_LIVE = 0x01000000
_MAX_U32 = 0xffffffff


def _encode_name(name: str, width: int) -> bytes:
    raw = name.encode("latin-1")
    if b"\0" in raw or len(raw) >= width:
        raise ValueError(f"name must fit in {width - 1} bytes and have no embedded NUL: {name!r}")
    return raw.ljust(width, b"\0")


class ContainerWriter:
    """Editable copy of a CCmF file, retaining original offsets where possible."""

    def __init__(self, original: bytes):
        scene = parse(original)
        self._data = bytearray(original)
        self._pages = [page.offset for page in scene.pages]
        self._page_capacity = scene.header.page_capacity
        self.capacity = scene.header.capacity
        self.entry_count = scene.header.entry_count
        self._block_use = Counter(e.offset for e in scene.entries if e.offset)
        self._tokens = {r.opaque_word for c in scene.classes() for r in c.resources if r.opaque_word > 1}
        # Pointer-shaped references, not file offsets. Leave a gap beyond the saved heap range.
        highest = max((t for t in self._tokens if t < 0x7fff0000), default=0x00ffffff)
        self._next_token = (highest + 0x10007) & ~7

    @classmethod
    def from_file(cls, path: str | Path) -> "ContainerWriter":
        return cls(Path(path).read_bytes())

    def to_bytes(self) -> bytes:
        return bytes(self._data)

    def write(self, path: str | Path) -> None:
        Path(path).write_bytes(self._data)

    def classes(self) -> tuple[ResourceClass, ...]:
        return _read_classes(self.payload, self.entry_count)

    def _entry_position(self, slot: int) -> int:
        if not 0 <= slot < self.entry_count:
            raise IndexError(f"CCmF slot {slot} is outside the live directory")
        page, index = divmod(slot, self._page_capacity)
        return self._pages[page] + _RECORD.size * (index + 1)

    def payload(self, slot: int) -> bytes | None:
        _, length, start = _RECORD.unpack_from(self._data, self._entry_position(slot))
        if not start:
            return None
        start += _RECORD.size
        return bytes(memoryview(self._data)[start:start + length])

    def _append_block(self, payload: bytes | bytearray, next_offset: int = 0) -> int:
        start = len(self._data)
        span = len(payload) + _RECORD.size
        if start + span > _MAX_U32:
            raise FormatError("CCmF file exceeds 32-bit offsets")
        self._data.extend(_RECORD.pack(span, len(payload), next_offset))
        self._data.extend(payload)
        return start

    def replace_slot(self, slot: int, payload: bytes | bytearray | None) -> None:
        """Replace bytes in place if size matches and the block is not aliased; otherwise relocate."""
        entry = self._entry_position(slot)
        flags, old_length, old_offset = _RECORD.unpack_from(self._data, entry)
        length = len(payload) if payload is not None else 0
        if length and payload is not None:
            if length == old_length and self._block_use[old_offset] == 1:
                start = old_offset + _RECORD.size
                self._data[start:start + length] = payload
                return
            offset = self._append_block(payload)
            self._block_use[offset] = 1
        else:
            offset = 0
        if old_offset:
            self._block_use[old_offset] -= 1
        _RECORD.pack_into(self._data, entry, flags, length, offset)

    def patch_slot(self, slot: int, offset: int, patch: bytes) -> None:
        """Change a payload subrange without changing its length."""
        _, length, start = _RECORD.unpack_from(self._data, self._entry_position(slot))
        if not start or offset < 0 or offset + len(patch) > length:
            raise FormatError(f"patch at +0x{offset:x} exceeds CCmF slot {slot}")
        start += _RECORD.size
        if self._block_use[start - _RECORD.size] == 1:
            self._data[start + offset:start + offset + len(patch)] = patch
        else:
            payload = self._data[start:start + length]
            payload[offset:offset + len(patch)] = patch
            self.replace_slot(slot, payload)

    def allocate_slots(self, count: int = 1) -> int:
        """Allocate consecutive live slots and return the first slot ID."""
        if count < 1 or self.entry_count + count > _MAX_U32 // _RECORD.size:
            raise ValueError("invalid CCmF slot allocation count")
        first = self.entry_count
        end = first + count
        while end > self.capacity:
            page_size = self._page_capacity * _RECORD.size
            offset = self._append_block(bytes(page_size))
            _U32.pack_into(self._data, self._pages[-1] + 8, offset)
            self._pages.append(offset)
            self.capacity += self._page_capacity
            _U32.pack_into(self._data, 0x24c, self.capacity * _RECORD.size)
            _U32.pack_into(self._data, 0x260, self.capacity)
        self.entry_count = end
        _U32.pack_into(self._data, 0x264, end)
        for slot in range(first, end):
            _RECORD.pack_into(self._data, self._entry_position(slot), _LIVE, 0, 0)
        return first

    def new_token(self) -> int:
        """Reserve a fresh 8-byte-aligned reference token within the 32-bit address range."""
        while self._next_token in self._tokens:
            self._next_token += 8
        token = self._next_token
        if token >= 0x80000000:
            raise FormatError("CCmF token range exhausted")
        self._tokens.add(token)
        self._next_token += 8
        return token

    def _append_record(self, table_id: int, header_id: int, record: bytes, grow_by: int) -> None:
        _, table, size, count = _read_table(self.payload, self.entry_count, table_id, header_id, len(record))
        capacity = len(table) // size
        if count == capacity:
            capacity += grow_by
            self.replace_slot(table_id, table + record + bytes((grow_by - 1) * size))
        else:
            self.patch_slot(table_id, count * size, record)
        self.patch_slot(header_id, 4, _U32.pack(capacity))
        self.patch_slot(header_id, 12, _U32.pack(count + 1))

    def add_class(self, name: str) -> ResourceClass:
        """Add a class with its empty instance table and header."""
        raw_name = _encode_name(name, 16)
        if not name or any(group.name == name for group in self.classes()):
            raise ValueError(f"empty or duplicate CCmF class name {name!r}")
        table_id = self.allocate_slots(2)
        header_id = table_id + 1
        self.replace_slot(table_id, bytes(32 * 60))
        self.replace_slot(header_id, _TABLE_HEADER.pack(60, 32, 32, 0, 0, 0, 0, 0))
        record = raw_name + _PAIR.pack(table_id, header_id) + bytes(8)
        self._append_record(16, 17, record, 16)
        return ResourceClass(name, table_id, header_id, (), record)

    def add_resource(self, class_name: str, name: str, payload: bytes | bytearray | None,
                     auxiliary: bytes | None = None, *, token: int | None = None,
                     source_record: bytes | None = None) -> Resource:
        """Append one named pair of slots; pass an explicit token only for a reserved alias."""
        group = next((c for c in self.classes() if c.name == class_name), None)
        if group is None:
            group = self.add_class(class_name)
        name_width, _, size, _ = _read_table(self.payload, self.entry_count, group.table_id, group.header_id, 60)
        raw_name = _encode_name(name, name_width)
        record = bytearray(source_record if source_record is not None else bytes(size))
        if len(record) != size:
            raise ValueError("incorrect source name-record size")
        if token is None:
            token = self.new_token()
        elif token not in self._tokens:
            raise ValueError("reserve a reference token with new_token() before using it")
        ident = self.allocate_slots(2)
        _RECORD.pack_into(record, 0, token, ident, ident + 1)
        record[12:12 + name_width] = raw_name
        self.replace_slot(ident, payload)
        self.replace_slot(ident + 1, auxiliary)
        self._append_record(group.table_id, group.header_id, bytes(record), 32)
        return Resource(ident, ident + 1, name, token, bytes(record))

    def _resource_position(self, slot: int) -> tuple[ResourceClass, int, Resource]:
        for group in self.classes():
            for i, resource in enumerate(group.resources):
                if resource.id == slot:
                    return group, i, resource
        raise KeyError(f"no name record for slot {slot}")

    def rename_resource(self, slot: int, name: str) -> None:
        """Rename an instance in its name table; object payloads are separate."""
        group, index, _ = self._resource_position(slot)
        width, _, size, _ = _read_table(self.payload, self.entry_count, group.table_id, group.header_id, 60)
        self.patch_slot(group.table_id, index * size + 12, _encode_name(name, width))

    def remove_resource(self, slot: int) -> None:
        """Remove one live name-table entry and clear its two directory slots."""
        group, index, resource = self._resource_position(slot)
        _, table, size, count = _read_table(self.payload, self.entry_count, group.table_id, group.header_id, 60)
        last = count * size
        self.patch_slot(group.table_id, index * size, table[(index + 1) * size:last] + bytes(size))
        self.patch_slot(group.header_id, 12, _U32.pack(count - 1))
        self.replace_slot(slot, None)
        self.replace_slot(resource.auxiliary_id, None)
