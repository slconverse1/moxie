"""The `compress` package: DEFLATE, zlib and gzip, checked against Python's zlib and gzip in both directions, plus the checksums and the error cases, in both dialects.  Run: python3 tests/run_compress.py"""
import gzip, os, random, subprocess, sys, tempfile, zlib
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

random.seed(7)
INPUTS = [b"", b"a", b"abc", b"hello hello hello hello world", b"x" * 300,
          ("the quick brown fox jumps over the lazy dog. " * 8).encode(),
          bytes(random.randrange(256) for _ in range(120))]

def raw(data, level):
    c = zlib.compressobj(level, zlib.DEFLATED, -15)
    return c.compress(data) + c.flush()

def hexlit(b):
    return f'from_hex("{b.hex()}")'

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *flags, f.name], cwd=ROOT, capture_output=True, timeout=900)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).decode(errors="replace")

HEAD = ["import compress", "import encoding", "fn from_hex(h String) Array[Byte]", "  unwrap(encoding.hex_decode(h))",
        "fn show(r Result[Array[Byte], Error]) String", "  when r", "    Ok(b) -> encoding.hex_encode(b)", "    Err(e) -> \"ERR \" + e.message"]

def build():
    lines = list(HEAD)
    expect = []
    for d in INPUTS:
        for lvl in (0, 1, 9):
            lines.append(f"println(show(compress.inflate({hexlit(raw(d, lvl))})))")
            expect.append(d.hex())
        lines.append(f"println(show(compress.zlib_decompress({hexlit(zlib.compress(d, 6))})))")
        expect.append(d.hex())
        lines.append(f"println(show(compress.gzip_decompress({hexlit(gzip.compress(d, 6, mtime=0))})))")
        expect.append(d.hex())
    for d in INPUTS:
        lines.append(f"println(encoding.hex_encode(compress.deflate({hexlit(d)})))")
        lines.append(f"println(encoding.hex_encode(compress.zlib_compress({hexlit(d)})))")
        lines.append(f"println(encoding.hex_encode(compress.gzip_compress({hexlit(d)})))")
    lines.append('println(compress.crc32(to_utf8("hello world")))')
    lines.append('println(compress.adler32(to_utf8("abc")))')
    lines.append('println(show(compress.zlib_decompress(from_hex("789c4b4c4a06000000000000"))))')
    lines.append('println(show(compress.zlib_decompress(from_hex("48656c6c6f"))))')
    lines.append('println(show(compress.gzip_decompress(from_hex("1f8b0800000000000003"))))')
    return "\n".join(lines) + "\n", expect

fails = []
src, expect = build()
for flags in ((), ("--gc",)):
    tag = " (gc)" if flags else ""
    rc, out = run(src, flags)
    got = out.split("\n")
    if got and got[-1] == "":
        got = got[:-1]
    n = len(expect)
    ok_read = got[:n] == expect
    print(("ok    " if rc == 0 and ok_read else "FAIL  ") + "moxie reads raw, zlib and gzip streams that Python wrote" + tag)
    if not (rc == 0 and ok_read):
        fails.append("read")
        print(f"      rc={rc}: {out[:300]!r}")
    # writer output: decode with Python
    w = got[n:n + 3 * len(INPUTS)]
    ok_write = len(w) == 3 * len(INPUTS)
    for j, d in enumerate(INPUTS):
        if not ok_write:
            break
        try:
            ok_write = ok_write and zlib.decompressobj(-15).decompress(bytes.fromhex(w[3 * j])) == d
            ok_write = ok_write and zlib.decompress(bytes.fromhex(w[3 * j + 1])) == d
            ok_write = ok_write and gzip.decompress(bytes.fromhex(w[3 * j + 2])) == d
        except Exception:
            ok_write = False
    print(("ok    " if ok_write else "FAIL  ") + "Python reads what moxie wrote (deflate, zlib, gzip)" + tag)
    if not ok_write: fails.append("write")
    tail = got[n + 3 * len(INPUTS):]
    checks = [len(tail) == 5, len(tail) == 5 and tail[0] == str(zlib.crc32(b"hello world")),
              len(tail) == 5 and tail[1] == str(zlib.adler32(b"abc"))]
    checks += [len(tail) == 5 and tail[k].startswith("ERR ") for k in (2, 3, 4)]
    ok_sums = all(checks)
    print(("ok    " if ok_sums else "FAIL  ") + "CRC-32 and Adler-32 match; bad input is an error" + tag + ("" if ok_sums else f"  {tail}"))
    if not ok_sums: fails.append("sums")
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
