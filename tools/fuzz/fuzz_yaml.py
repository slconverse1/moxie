# Random documents checked against PyYAML (yaml) or ElementTree (xml). Usage: python3 tools/fuzz/fuzz_yaml.py SEED COUNT
import json, os, random, subprocess, sys, tempfile
import yaml as pyyaml
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
rnd = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
N = int(sys.argv[2]) if len(sys.argv) > 2 else 120

WORDS = ["alpha", "beta gamma", "x1", "run it", "a-b", "http_x", "tab\\there", "say \\\"hi\\\""]
def scalar():
    k = rnd.randrange(9)
    if k == 0: return str(rnd.randint(-999, 999))
    if k == 1: return "0x" + format(rnd.randint(0, 65535), "x")
    if k == 2: return repr(round(rnd.uniform(-100, 100), 3))
    if k == 3: return rnd.choice(["true", "false", "null", "~"])
    if k == 4: return rnd.choice(["'single quoted'", "\"double \\\"q\\\"\"", "\"esc \\u0041\\n\""])
    if k == 5: return rnd.choice([".inf", "-.inf"])
    if k == 6: return "[" + ", ".join(str(rnd.randint(0, 9)) for _ in range(rnd.randint(0, 4))) + "]"
    return rnd.choice(WORDS)

KEYS = [0]
def block(ind, depth):
    lines = []
    kind = rnd.choice(["map", "seq"])
    for _ in range(rnd.randint(1, 3)):
        pad = " " * ind
        if kind == "map":
            KEYS[0] += 1
            key = "k" + str(KEYS[0])
            if depth < 2 and rnd.random() < 0.3:
                lines.append(f"{pad}{key}:")
                lines += block(ind + 2, depth + 1)
            elif rnd.random() < 0.15:
                ch = rnd.choice(["|", ">", "|-", ">+", "|+", ">-"])
                lines.append(f"{pad}{key}: {ch}")
                for _ in range(rnd.randint(1, 3)):
                    if rnd.random() < 0.3: lines.append("")
                    lines.append(" " * (ind + 2) + rnd.choice(["one line", "two: words # kept", "x = \"q\""]))
            else:
                lines.append(f"{pad}{key}: {scalar()}")
        else:
            if depth < 2 and rnd.random() < 0.3:
                lines.append(f"{pad}-")
                lines += block(ind + 2, depth + 1)
            else:
                lines.append(f"{pad}- {scalar()}")
    return lines

docs = []
while len(docs) < N:
    body = "\n".join(block(0, 0)) + "\n"
    try:
        expect = pyyaml.safe_load(body)
    except Exception:
        continue
    if expect is None or not isinstance(expect, (dict, list)): continue
    if isinstance(expect, float) or any(isinstance(v, float) and v != v for v in [expect]): continue
    docs.append(body)

lines = ["import yaml", "import json (Dyn)", "fn show(r Result[Dyn, Error]) String",
         "  when r", "    Ok(d) -> yaml.write(d) + \"|END|\"", "    Err(e) -> \"ERR \" + e.message + \"|END|\""]
for d in docs:
    lines.append(f"println(show(yaml.parse({json.dumps(d, ensure_ascii=False)})))")
src = "\n".join(lines) + "\n"
with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False, encoding="utf-8") as f:
    f.write(src)
r = subprocess.run([sys.executable, "-m", "moxie", "run", f.name], cwd=ROOT, capture_output=True, timeout=900)
os.unlink(f.name)
out = (r.stdout + r.stderr).decode("utf-8", "replace")
chunks = out.split("|END|\n")
bad = 0
for i, d in enumerate(docs):
    if i >= len(chunks) - 1:
        print("missing output at doc", i); bad += 1; break
    got = chunks[i].strip("\n") + "\n"
    if got.startswith("ERR "):
        print("MOXIE ERR on doc", i, repr(got[:160])); print(repr(d)); bad += 1; continue
    try:
        same = pyyaml.safe_load(got) == pyyaml.safe_load(d)
    except Exception as e:
        same = False
    if not same:
        bad += 1
        if bad <= 3:
            print("DIFF doc", i); print(repr(d)); print("moxie wrote:", repr(got))
print(f"seed {sys.argv[1] if len(sys.argv)>1 else 1}: {len(docs) - bad} of {len(docs)} agree with PyYAML")
