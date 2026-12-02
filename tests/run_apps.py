"""The five application areas Moxie is built for (superpower 3): functional programming, SQL databases, networking, data
science, and AI and machine learning.  Each case is a small program: "run" must exit 0 with exactly the expected output;
"reject" must fail `moxie check` (a compile-time error).  The network case runs an existing program that talks over loopback.
Run: python3 tests/run_apps.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = os.path.join(ROOT, "tests")
EXPECT_HTTP = "200 hello, mixer\n200 you said: héllo\n404 nothing at /nope\n"

SQL_HEAD = '''conn = Connection.memory()?
_ = sql(conn):
  CREATE TABLE telemetry (id INTEGER, value REAL, active BOOLEAN)
_ = sql(conn):
  CREATE TABLE accounts (id INTEGER, balance INTEGER)
_ = sql(conn):
  INSERT INTO telemetry VALUES (1, 0.9, true), (2, 0.2, true), (3, 0.7, true)
_ = sql(conn):
  INSERT INTO accounts VALUES (1, 100), (2, 50)
'''
TRANSFER = '''fn move_funds(tx Connection, from_id Int, to_id Int, amount Int) Result[Unit, Error]
  debit = sql(tx):
    UPDATE accounts SET balance = balance - $amount WHERE id = $from_id
  _ = debit?
  credit = sql(tx):
    UPDATE accounts SET balance = balance + $amount WHERE id = $to_id
  _ = credit?
  Ok(())
fn transfer(conn Connection, from_id Int, to_id Int, amount Int) Result[Unit, Error]
  transaction(conn, move_funds(_, from_id, to_id, amount))
'''
HS = "import stats\nxs Array[Double] = (2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0)\nhours Array[Double] = (1.0, 2.0, 3.0, 4.0, 5.0)\nscore Array[Double] = (52.0, 58.0, 65.0, 70.0, 78.0)\n"
ML = "import ml\nxs Array[Double] = (0.0, 1.0, 2.0, 3.0)\nys Array[Double] = (0.0, 0.0, 1.0, 1.0)\n"

# (area, name, source, mode, expected): mode "run" compares stdout exactly; "reject" needs a nonzero `check` exit
CASES = [
 ("fp", "map then collect doubles each element", 'println(List(1, 2, 3) |> map((n) -> n * 2) |> collect())\n', "run", "List(2, 4, 6)"),
 ("fp", "filter then collect keeps the evens", 'println(List(1, 2, 3, 4) |> filter((n) -> n % 2 == 0) |> collect())\n', "run", "List(2, 4)"),
 ("fp", "frequencies counts each value", 'println(frequencies(List("a", "b", "a")))\n', "run", 'Dict("a" -> 2, "b" -> 1)'),
 ("fp", "fmap over Some", 'println(hs{(_ * 3) <$> Some(4)})\n', "run", "Some(12)"),
 ("fp", "fmap over Ok", 'println(hs{(_ + 1) <$> Ok(2)})\n', "run", "Ok(3)"),
 ("fp", "map with a function for the wrong element type", 'println(List(1, 2) |> map((s String) -> s) |> collect())\n', "reject", None),
 ("fp", "fmap over Some with a clash", 'println(hs{(_ + 1) <$> Some("a")})\n', "reject", None),
 ("fp", "a list of functions must share one signature", 'hs = List((x Int) -> x + 1, (x String) -> x)\nprintln(hs)\n', "reject", None),
 ("sql", "insert, then select the rows that match", SQL_HEAD + 'rows = sql(conn):\n  SELECT id FROM telemetry WHERE value >= 0.5 ORDER BY id\nfor r in rows?\n  println(r.id)\n',
  "run", "1\n3"),
 ("sql", "a transaction moves money as one step", SQL_HEAD + TRANSFER + 'println(transfer(conn, 1, 2, 30))\nbal = sql(conn):\n  SELECT id, balance FROM accounts ORDER BY id\nfor r in bal?\n  println("${r.id} ${r.balance}")\n',
  "run", "Ok(())\n1 70\n2 80"),
 ("sql", "? in a function that does not return Result", SQL_HEAD + 'fn count(conn Connection) Int\n  rows = sql(conn):\n    SELECT id FROM telemetry\n  rows?\n  0\nprintln(count(conn))\n',
  "reject", None),
 ("net", "client and server over loopback", None, "http", EXPECT_HTTP),
 ("net", "a fiber abort ends the program while another fiber waits on a socket", None, "abort", None),
 ("data", "mean, variance, standard deviation, median", HS + 'println("${stats.mean(xs)} ${stats.variance(xs)} ${stats.stddev(xs)} ${stats.median(xs)}")\n', "run", "5.0 4.0 2.0 4.5"),
 ("data", "covariance and correlation", HS + 'println("${stats.covariance(hours, score):.4f}")\nprintln(stats.correlation(hours, score))\n', "run",
  "12.8000\nOk(0.9980525784828885)"),
 ("data", "a list that does not vary has no correlation", "import stats\nsame Array[Double] = (3.0, 3.0, 3.0)\nys Array[Double] = (1.0, 2.0, 3.0)\nprintln(stats.correlation(same, ys))\n",
  "run", 'Err(Error(code: 1, message: "correlation: a list that does not vary has no correlation"))'),
 ("data", "mean of a List instead of an Array", 'import stats\nprintln(stats.mean(List(1.0, 2.0)))\n', "reject", None),
 ("data", "a Double statistic given an array of strings", 'import stats\nss Array[String] = ("1", "2")\nprintln(stats.mean(ss))\n', "reject", None),
 ("ml", "sigmoid is one half at zero and goes to 0 or 1 at the ends", 'import ml\nprintln(ml.sigmoid(0.0))\nprintln(ml.sigmoid(20.0) > 0.99)\nprintln(ml.sigmoid(-20.0) < 0.01)\n',
  "run", "0.5\ntrue\ntrue"),
 ("ml", "fit learns a boundary between the two groups", ML + 'when ml.fit(xs, ys, 0.5, 2000)\n  Err(e) -> println("no model")\n  Ok(m) -> println("${ml.classify(m, 0.0)} ${ml.classify(m, 3.0)}")\n',
  "run", "0.0 1.0"),
 ("ml", "fit with no steps keeps the starting model", ML + 'println(ml.fit(xs, ys, 0.5, 0))\n', "run", "Ok(Model(weight: 0.0, bias: 0.0))"),
 ("ml", "sigmoid of a String is a compile error", 'import ml\nprintln(ml.sigmoid("x"))\n', "reject", None),
 ("ml", "labels of the wrong type are a compile error", 'import ml\nxs Array[Double] = (0.0, 1.0)\nys Array[String] = ("a", "b")\nprintln(ml.fit(xs, ys, 0.5, 10))\n',
  "reject", None),
]

def write(src):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "main.mxi")
    open(p, "w", encoding="utf-8").write(src)
    return p

def moxie(*args):
    return subprocess.run([sys.executable, "-m", "moxie", *args], cwd=ROOT, capture_output=True, text=True,
                          env=dict(os.environ, PYTHONPATH=ROOT), timeout=120)

fails = []
for area, name, src, mode, expected in CASES:
    detail = ""
    try:
        if mode == "http":
            r = moxie("run", os.path.join(T, "http_loopback.mxi"))
            ok = r.stdout == expected and r.returncode == 0
        elif mode == "abort":
            r = moxie("run", os.path.join(T, "abort_with_open_socket.mxi"))
            ok = "abort in fiber server" in r.stderr and r.returncode != 0
        elif mode == "run":
            r = moxie("run", write(src))
            ok = r.returncode == 0 and (expected is None or r.stdout.strip() == expected)
        else:
            r = moxie("check", write(src))
            ok = r.returncode != 0 and "error" in (r.stdout + r.stderr)
        detail = (r.stdout + r.stderr).strip()[-200:]
    except subprocess.TimeoutExpired:
        ok, detail = False, "timed out"
    print(("ok    " if ok else "FAIL  ") + f"[{area}] {name}" + ("" if ok else f"  -> {detail!r}"))
    if not ok:
        fails.append(name)
print(f"{len(fails)} of {len(CASES)} failed")
sys.exit(1 if fails else 0)
