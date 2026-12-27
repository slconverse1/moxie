"""The web REPL renumbers its `$resN` labels as new results arrive (docs/repl.html, addOut).  The page's
label format is the one the Python REPL prints: `$res1 Int = 2`.  Run: python3 tests/run_repl_labels.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = r'''
const fs = require('fs');
const html = fs.readFileSync(process.argv[2], 'utf8');
const grab = name => { const i = html.indexOf('function ' + name + '('); let d = 0, j = html.indexOf('{', i);
  for (; j < html.length; j++) { if (html[j] === '{') d++; else if (html[j] === '}') { d--; if (d === 0) break; } } return html.slice(i, j + 1); };
class El { constructor() { this.children = []; this.textContent = ''; this.className = ''; } append(...xs) { this.children.push(...xs); } }
const document = { createElement: () => new El(), createTextNode: t => ({ textContent: t }) };
const log = new El(), box = { scrollTop: 0, scrollHeight: 0 };
let labels = [], track = true;
const add = text => { const s = new El(); s.textContent = text; log.append(s); return s; };
const scrollDown = () => {};
eval(grab('addOut'));
addOut('$res1 Int = 1\n');
addOut('$res1 Int = 2\n');
addOut('println x\n$res1 Int = 3\n');
const text = c => (c.children && c.children.length) ? c.children.map(text).join('') : (c.textContent === undefined ? '' : c.textContent);
process.stdout.write(log.children.map(text).join('|'));
'''
def main():
    d = tempfile.mkdtemp()
    js = os.path.join(d, "labels.js")
    open(js, "w").write(JS)
    r = subprocess.run(["node", js, os.path.join(ROOT, "docs", "repl.html")], capture_output=True, text=True)
    want = "|$res3 Int = 1\n||$res2 Int = 2\n|println x\n|$res1 Int = 3\n"
    ok = r.returncode == 0 and r.stdout == want
    print(("ok    " if ok else "FAIL  ") + "three results: the older labels move up" + ("" if ok else f"  -> {r.stdout!r} {r.stderr[:200]!r}"))
    print("all passed" if ok else "FAILED")
    return 0 if ok else 1
if __name__ == "__main__":
    sys.exit(main())
