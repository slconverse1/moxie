"""The `digest` package: SHA-256 and HMAC-SHA-256 against hashlib and hmac, over lengths that cross the padding boundaries, in both dialects.  Run: python3 tests/run_digest.py"""
import hashlib, hmac, os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TEXTS = ["", "abc", "a", "The quick brown fox jumps over the lazy dog"] + ["x" * n for n in (54, 55, 56, 63, 64, 65, 119, 120, 128, 1000)] + ["héllo wörld ✓"]
KEYS = ["", "key", "k" * 64, "k" * 65, "longer key " * 10]

def build():
    lines = ["import digest"]
    for t in TEXTS:
        lines.append(f'println(digest.sha256_hex("{t}"))')
    for k in KEYS:
        lines.append(f'println(digest.hmac_sha256_hex("{k}", "message"))')
    return "\n".join(lines) + "\n"

def expected():
    out = []
    for t in TEXTS:
        out.append(hashlib.sha256(t.encode()).hexdigest())
    for k in KEYS:
        out.append(hmac.new(k.encode(), b"message", hashlib.sha256).hexdigest())
    return out

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False, encoding="utf-8") as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *flags, f.name], cwd=ROOT, capture_output=True, timeout=600)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).decode(errors="replace")

fails = []
want = expected()
for flags in ((), ("--gc",)):
    rc, out = run(build(), flags)
    got = out.split()
    ok = rc == 0 and got == want
    print(("ok    " if ok else "FAIL  ") + "sha256 and hmac over boundary lengths" + (" (gc)" if flags else ""))
    if not ok:
        fails.append("digest")
        bad = [i for i, (g, w) in enumerate(zip(got, want)) if g != w]
        print(f"      rc={rc} lines={len(got)}/{len(want)} first mismatch at {bad[:3]}: {out[:300]!r}")
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
