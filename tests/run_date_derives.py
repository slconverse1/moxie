"""Date, Time, DateTime and Period derive show, eq, ord and hash (spec: Calendar arithmetic), so they print, compare and serve
as Dict keys. Run: python3 tests/run_date_derives.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = [
 ("a Date prints", "println(show(Date(2026, 11, 4)))\n", 0, "Date(year: 2026, month: 11, day: 4)"),
 ("a Date compares", "println(Date(2026, 1, 1) < Date(2026, 1, 2))\n", 0, "true"),
 ("a Date is a Dict key", "d = Dict(Date(2026, 1, 1) -> 1, Date(2026, 1, 1) -> 2)\nprintln(len(d))\n", 0, "1"),
 ("a Time prints", "println(show(Time(9, 0, 0, 0)))\n", 0, "Time(hour: 9, minute: 0, second: 0, nano: 0)"),
 ("a Time compares", "println(Time(10, 0, 0, 0) > Time(9, 0, 0, 0))\n", 0, "true"),
 ("a DateTime prints", "println(show(DateTime(2026, 11, 4)))\n", 0, "DateTime(year: 2026, month: 11, day: 4, hour: 0"),
 ("a Period prints", "println(show(Period(0, 0, 3)))\n", 0, "Period(years: 0, months: 0, days: 3)"),
 ("a Period is equal to itself", "println(Period(0, 0, 3) == Period(0, 0, 3))\n", 0, "true"),
 ("a Date is not Numeric", "fn n[T Numeric](x T) Int\n  1\n\nprintln(n(Date(2026, 11, 4)))\n", 2, "`Date` doesn't implement `Numeric`"),
]
fails = []
for name, src, rc_want, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True, timeout=90)
    drop(f)
    o = r.stdout + r.stderr
    ok = (r.returncode == rc_want) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f" -> rc={r.returncode} {o.strip()[:300]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
