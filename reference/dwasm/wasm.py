"""A minimal WebAssembly binary encoder.

Only the sections and instructions this compiler emits are implemented. Nothing
here parses WebAssembly; the binary is handed to a real runtime for validation.
"""

import struct

I32 = 0x7F
I64 = 0x7E
F64 = 0x7C
V128 = 0x7B
VOID = 0x40

VALTYPE = {"i32": I32, "i64": I64, "f64": F64, "v128": V128, "void": VOID}

MAGIC = b"\x00asm" + b"\x01\x00\x00\x00"


def uleb(value):
    if value < 0:
        raise ValueError("uleb of a negative number")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def sleb(value):
    out = bytearray()
    more = True
    while more:
        byte = value & 0x7F
        value >>= 7
        if (value == 0 and not byte & 0x40) or (value == -1 and byte & 0x40):
            more = False
        else:
            byte |= 0x80
        out.append(byte)
    return bytes(out)


def vec(items):
    return uleb(len(items)) + b"".join(items)


def name(text):
    raw = text.encode("utf-8")
    return uleb(len(raw)) + raw


def section(section_id, payload):
    return bytes([section_id]) + uleb(len(payload)) + payload


def f64_bytes(value):
    return struct.pack("<d", value)


class Module:
    """Builds a module with one import, one memory, exports and data segments."""

    def __init__(self, memory_pages=1):
        self.types = []
        self.imports = []
        self.functions = []  # list of (type_index, body_bytes, locals)
        self.exports = []  # list of (name, kind, index)
        self.data = []  # list of (offset, bytes)
        self.memory_pages = memory_pages
        self.globals = []  # (valtype, initial integer)

    def add_type(self, params, results):
        sig = (tuple(params), tuple(results))
        for index, existing in enumerate(self.types):
            if existing == sig:
                return index
        self.types.append(sig)
        return len(self.types) - 1

    def add_import(self, module_name, field_name, type_index):
        self.imports.append((module_name, field_name, type_index))
        return len(self.imports) - 1

    def add_function(self, type_index, locals_, body):
        self.functions.append((type_index, locals_, body))
        return len(self.imports) + len(self.functions) - 1

    def add_export(self, export_name, kind, index):
        self.exports.append((export_name, kind, index))

    def add_data(self, offset, payload):
        self.data.append((offset, payload))

    def encode(self):
        out = bytearray(MAGIC)

        if self.types:
            entries = []
            for params, results in self.types:
                entry = bytearray(b"\x60")
                entry += vec([bytes([VALTYPE[p]]) for p in params])
                entry += vec([bytes([VALTYPE[r]]) for r in results])
                entries.append(bytes(entry))
            out += section(1, vec(entries))

        if self.imports:
            entries = []
            for module_name, field_name, type_index in self.imports:
                entries.append(name(module_name) + name(field_name) + b"\x00" + uleb(type_index))
            out += section(2, vec(entries))

        if self.functions:
            out += section(3, vec([uleb(t) for t, _, _ in self.functions]))

        out += section(5, vec([b"\x00" + uleb(self.memory_pages)]))

        if self.globals:
            entries = []
            for valtype, value in self.globals:
                init = (b"\x41" if valtype == "i32" else b"\x42") + sleb(value) + b"\x0b"
                entries.append(bytes([VALTYPE[valtype], 1]) + init)
            out += section(6, vec(entries))

        if self.exports:
            entries = []
            for export_name, kind, index in self.exports:
                entries.append(name(export_name) + bytes([kind]) + uleb(index))
            out += section(7, vec(entries))

        if self.functions:
            bodies = []
            for _, locals_, body in self.functions:
                groups = []
                for count, valtype in locals_:
                    groups.append(uleb(count) + bytes([VALTYPE[valtype]]))
                payload = vec(groups) + body + b"\x0b"
                bodies.append(uleb(len(payload)) + payload)
            out += section(10, vec(bodies))

        if self.data:
            segments = []
            for offset, payload in self.data:
                segments.append(b"\x00" + b"\x41" + sleb(offset) + b"\x0b" + uleb(len(payload)) + payload)
            out += section(11, vec(segments))

        return bytes(out)


# Instructions used by the code generator.
UNREACHABLE = b"\x00"
NOP = b"\x01"
BLOCK = b"\x02"
LOOP = b"\x03"
IF = b"\x04"
ELSE = b"\x05"
END = b"\x0b"
BR = b"\x0c"
BR_IF = b"\x0d"
RETURN = b"\x0f"
CALL = b"\x10"
DROP = b"\x1a"
LOCAL_GET = b"\x20"
LOCAL_SET = b"\x21"
LOCAL_TEE = b"\x22"
I32_LOAD = b"\x28"
I32_STORE = b"\x36"
I32_STORE8 = b"\x3a"
I32_CONST = b"\x41"
I64_CONST = b"\x42"
F64_CONST = b"\x44"
I32_EQZ = b"\x45"
I32_EQ = b"\x46"
I32_NE = b"\x47"
I32_LT_S = b"\x48"
I32_GT_S = b"\x4a"
I32_LE_S = b"\x4c"
I32_GE_S = b"\x4e"
I32_AND = b"\x71"
SELECT = b"\x1b"
I64_AND = b"\x83"
I64_EQZ = b"\x50"
I64_EQ = b"\x51"
I64_NE = b"\x52"
I64_LT_S = b"\x53"
I64_GT_S = b"\x55"
I64_LE_S = b"\x57"
I64_GE_S = b"\x59"
F64_EQ = b"\x61"
F64_NE = b"\x62"
F64_LT = b"\x63"
F64_GT = b"\x64"
F64_LE = b"\x65"
F64_GE = b"\x66"
I32_ADD = b"\x6a"
I32_SUB = b"\x6b"
I32_MUL = b"\x6c"
I32_DIV_S = b"\x6d"
I32_REM_S = b"\x6f"
I64_ADD = b"\x7c"
I64_SUB = b"\x7d"
I64_MUL = b"\x7e"
I64_DIV_S = b"\x7f"
I64_DIV_U = b"\x80"
I64_REM_S = b"\x81"
I64_REM_U = b"\x82"
F64_ADD = b"\xa0"
F64_SUB = b"\xa1"
F64_MUL = b"\xa2"
F64_DIV = b"\xa3"
I32_WRAP_I64 = b"\xa7"
I32_TRUNC_F64_S = b"\xaa"
I64_EXTEND_I32_S = b"\xac"
I64_TRUNC_F64_S = b"\xb0"
F64_CONVERT_I32_S = b"\xb7"
F64_CONVERT_I64_S = b"\xb9"


def i32_const(value):
    return I32_CONST + sleb(value)


def i64_const(value):
    return I64_CONST + sleb(value)


def f64_const(value):
    return F64_CONST + f64_bytes(value)


def global_get(index):
    return b"\x23" + uleb(index)


def global_set(index):
    return b"\x24" + uleb(index)


def local_get(index):
    return LOCAL_GET + uleb(index)


def local_set(index):
    return LOCAL_SET + uleb(index)


def call(index):
    return CALL + uleb(index)


def br(depth):
    return BR + uleb(depth)


def br_if(depth):
    return BR_IF + uleb(depth)


def i32_load(offset, align=2):
    return I32_LOAD + uleb(align) + uleb(offset)


def i32_store(offset, align=2):
    return I32_STORE + uleb(align) + uleb(offset)


def i32_store8(offset, align=0):
    return I32_STORE8 + uleb(align) + uleb(offset)
