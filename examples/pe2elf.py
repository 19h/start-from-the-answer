"""Put the sections of a 64-bit Windows program into an ELF file that the harness can load.

usage: pe2elf.py PROGRAM.exe OUT.elf

Every section stays at its address, the preferred image base plus its RVA, so the addresses in a
recording are those in the disassembler. Nothing else of the Windows loader's work is done. Imports
are not resolved, relocations are not applied and TLS callbacks do not run. If the region needs any
of that, supply it with --load and --stub.

The harness has memory up to 0x140600000 (SIZE in main.rs). With the usual image base of
0x140000000 that leaves 6 MB for the image.
"""

import struct
import sys

READ, WRITE, EXECUTE = (0x40000000, 4), (0x80000000, 2), (0x20000000, 1)   # PE flag, ELF flag

pe = open(sys.argv[1], "rb").read()
at, = struct.unpack_from("<I", pe, 0x3C)
signature, machine, count, optional, magic = struct.unpack_from("<4sHH12xH2xH", pe, at)
assert (signature, machine, magic) == (b"PE\0\0", 0x8664, 0x20B), "expected a 64-bit x86 PE file"
entry, = struct.unpack_from("<I", pe, at + 40)
base, = struct.unpack_from("<Q", pe, at + 48)
headers, = struct.unpack_from("<I", pe, at + 84)

segments = [("headers", base, headers, 4, pe[:headers])]
for i in range(count):
    name, size, rva, stored, offset, flags = struct.unpack_from("<8sIIII12xI", pe, at + 24 + optional + 40 * i)
    size = size or stored
    segments.append((name.rstrip(b"\0").decode("latin1"), base + rva, size,
                     sum(elf for bit, elf in (READ, WRITE, EXECUTE) if flags & bit), pe[offset:offset + min(size, stored)]))

place = 64 + 56 * len(segments)
table, body = b"", b""
for name, address, size, flags, content in segments:
    table += struct.pack("<IIQQQQQQ", 1, flags, place + len(body), address, address, len(content), size, 4096)
    body += content
    print(f"{name:8}  {address:x}  {size:#x} bytes, {len(content):#x} of them from the file")
head = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01", 2, 62, 1, base + entry, 64, 0, 0, 64, 56, len(segments), 0, 0, 0)
open(sys.argv[2], "wb").write(head + table + body)
