"""calendar: Date, Time, Period and their functions (moxie/system.py, moxie/mxprelude.py), in both dialects.  Run: python3 tests/run_calendar.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def run(src, gc=False):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    cmd = [sys.executable, "-m", "moxie"] + (["--gc"] if gc else []) + ["run", f.name]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, r.stdout + r.stderr
def d(y, m, dd):
    return f"Date(year: {y}, month: {m}, day: {dd})"
CASES = [
 ("month end clamps", f"println(add_months({d(2026,1,31)}, 1))\n", "Date(year: 2026, month: 2, day: 28)"),
 ("leap day plus a year", f"println(add_years({d(2024,2,29)}, 1))\n", "Date(year: 2025, month: 2, day: 28)"),
 ("add days", f"println(add_days({d(2026,1,31)}, 30))\n", "Date(year: 2026, month: 3, day: 2)"),
 ("days between", f"println(days_between({d(2026,1,1)}, {d(2026,12,25)}))\n", "358"),
 ("period between", f"println(period_between({d(2020,3,15)}, {d(2026,5,10)}))\n", "Period(years: 6, months: 1, days: 25)"),
 ("period is backwards", f"println(period_between({d(2026,5,10)}, {d(2020,3,15)}))\n", "Period(years: -6, months: -1, days: -25)"),
 ("add period", f"println(add_period({d(2026,1,31)}, Period(years: 1, months: 1, days: 5)))\n", "Date(year: 2027, month: 3, day: 5)"),
 ("date of a DateTime", "println(date_of(DateTime(year: 2026, month: 12, day: 6, hour: 19, minute: 45)))\n", "Date(year: 2026, month: 12, day: 6)"),
 ("time of a DateTime", "println(time_of(DateTime(year: 2026, month: 12, day: 6, hour: 19, minute: 45)))\n", "Time(hour: 19, minute: 45, second: 0, nano: 0)"),
 ("add time", "println(add_time(Time(hour: 10, minute: 15), 90m))\n", "Ok(Time(hour: 11, minute: 45"),
 ("add time past midnight is an Err", "println(add_time(Time(hour: 23), 90m))\n", "the time would pass midnight"),
 ("time between", "println(time_between(Time(hour: 8), Time(hour: 17, minute: 30)))\n", "570m"),
 ("Date plus Period is an operator", f"println({d(2026,1,31)} + Period(years: 0, months: 1, days: 0))\n", "Date(year: 2026, month: 2, day: 28)"),
 ("Period plus Date is the same", f"println(Period(years: 1, months: 0, days: 0) + {d(2026,1,31)})\n", "Date(year: 2027, month: 1, day: 31)"),
 ("Date minus Period", f"println({d(2026,3,1)} - Period(years: 0, months: 1, days: 1))\n", "Date(year: 2026, month: 1, day: 31)"),
 ("Date minus Date is a Period", f"println({d(2026,1,31)} - {d(2025,12,1)})\n", "Period(years: 0, months: 1, days: 30)"),
 ("Date minus Date is signed", f"println({d(2025,12,1)} - {d(2026,1,31)})\n", "Period(years: 0, months: -1, days: -30)"),
 ("Time plus Duration", "println(Time(hour: 10, minute: 15) + 90m)\n", "Time(hour: 11, minute: 45, second: 0, nano: 0)"),
 ("Duration plus Time", "println(90m + Time(hour: 10, minute: 15))\n", "Time(hour: 11, minute: 45, second: 0, nano: 0)"),
 ("Time minus Duration", "println(Time(hour: 10) - 30m)\n", "Time(hour: 9, minute: 30, second: 0, nano: 0)"),
 ("Time minus Time is a Duration", "println(Time(hour: 10) - Time(hour: 8, minute: 30))\n", "90m"),
 ("Time plus Duration past midnight aborts", "println(Time(hour: 23) + 2h)\n", "the time would pass midnight"),
 ("DateTime plus Duration", "println(DateTime(year: 2026, month: 12, day: 6, hour: 23, minute: 30) + 45m)\n", "DateTime(year: 2026, month: 12, day: 7, hour: 0, minute: 15, second: 0, nano: 0)"),
 ("DateTime minus Duration", "println(DateTime(year: 2026, month: 12, day: 6, hour: 0, minute: 30) - 2h)\n", "DateTime(year: 2026, month: 12, day: 5, hour: 22, minute: 30, second: 0, nano: 0)"),
 ("Duration plus DateTime", "println(1s + DateTime(year: 2026, month: 12, day: 6, hour: 23, minute: 30))\n", "DateTime(year: 2026, month: 12, day: 6, hour: 23, minute: 30, second: 1, nano: 0)"),
 ("DateTime minus DateTime is a Duration", "println(DateTime(year: 2026, month: 12, day: 6, hour: 23, minute: 30) - DateTime(year: 2026, month: 12, day: 5))\n", "2850m"),
 ("DateTime plus Duration past the last year aborts", "println(DateTime(year: 9999, month: 12, day: 31, hour: 23) + 1h)\n", "outside the range the calendar covers"),
 ("Date minus Date typed as a Date is a compile error", f"x Date = {d(2026,1,1)} - {d(2025,1,1)}\nprintln(x)\n", "mismatched types"),
 ("Date plus Date is a compile error", f"println({d(2026,1,1)} + {d(2026,1,2)})\n", "cannot apply `+`"),
 ("a bad year is an abort", f"println(add_years({d(9999,6,1)}, 1))\n", "outside 1 to 9999"),
]
fails = []
for name, body, want in CASES:
    for gc in (False, True):
        rc, out = run(body, gc)
        good = want in out
        print(("ok    " if good else "FAIL  ") + name + (" (gc)" if gc else "") + ("" if good else f"  -> rc={rc} {out.strip()[:300]!r}"))
        if not good:
            fails.append(name)
print(f"{len(CASES) * 2 - len(fails)} passed, {len(fails)} failed")
sys.exit(1 if fails else 0)
