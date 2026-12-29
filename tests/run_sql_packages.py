"""SQL inside an imported package is checked against the [database] schema and reads typed rows, as in the entry file.
Run: python3 tests/run_sql_packages.py"""
import os, sqlite3, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.abspath(__file__)) + "/.."
SCHEMA = "CREATE TABLE telemetry (id INTEGER, value REAL, active BOOLEAN);\n"
GOOD = "export fn rows(conn Connection) Result[Stream[(id Option[Int], value Option[Float], active Option[Bool])], Error]\n  r = sql(conn)\n    SELECT id, value, active FROM telemetry ORDER BY id\n  r\n"
BAD = GOOD.replace("value Option[Float]", "value Option[String]")
MAIN = 'import lib\nconn = Connection.open("tele.db")?\nr = lib.rows(conn)?\nfor t in r\n  println("${t.id} ${t.value} ${t.active}")\n'
fails = []
def run(lib_src, want_rc, want_word):
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "Moxie.toml"), "w").write('name = "app"\n\n[database]\nschema = "schema.sql"\n')
        open(os.path.join(d, "schema.sql"), "w").write(SCHEMA)
        c = sqlite3.connect(os.path.join(d, "tele.db"))
        c.execute("CREATE TABLE telemetry (id INTEGER, value REAL, active BOOLEAN)")
        c.execute("INSERT INTO telemetry VALUES (1, 0.9, 1), (2, 0.2, 0)")
        c.commit(); c.close()
        open(os.path.join(d, "lib.mxi"), "w").write(lib_src)
        open(os.path.join(d, "main.mxi"), "w").write(MAIN)
        r = subprocess.run([sys.executable, "-m", "moxie", "run", "main.mxi"], cwd=d, env=dict(os.environ, PYTHONPATH=ROOT),
                           capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr
for name, src, rc, word in [
    ("a package query with the schema's types runs with typed rows", GOOD, 0, "Some(true)"),
    ("a package query whose declared column type does not fit is an error", BAD, 2, "mismatched types"),
]:
    got_rc, out = run(src, rc, word)
    ok = got_rc == rc and word in out
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> rc={got_rc} {out[:200]!r}"))
    if not ok: fails.append(name)
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
