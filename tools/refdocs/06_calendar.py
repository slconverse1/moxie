DOCS = {}
def d(name, text, ex=(), shown=()):
    DOCS[name] = (text, list(ex), list(shown))

d("add_days", """Moves a `Date` by a number of days. A negative count moves it back. The result is a `Date`.

You can also write `date + n` for a `Period` of days; see `add_period`.

**Parameters**

- `d`: the `Date`.
- `n`: the number of days.

**Returns** the `Date` `n` days after `d`.""", ["add_days(Date(year: 2026, month: 1, day: 31), 30)", "add_days(Date(year: 2026, month: 3, day: 1), -1)"])

d("add_months", """Moves a `Date` by a number of months. If the day does not exist in the new month, it is clamped to that month's last day: January 31 plus one month is February 28, or 29 in a leap year.

**Parameters**

- `d`: the `Date`.
- `n`: the number of months, which may be negative.

**Returns** the `Date` `n` months after `d`.""", ["add_months(Date(year: 2026, month: 1, day: 31), 1)"])

d("add_years", """Moves a `Date` by a number of years. February 29 moves to February 28 in a year that is not a leap year.

**Parameters**

- `d`: the `Date`.
- `n`: the number of years, which may be negative.

**Returns** the `Date` `n` years after `d`.""", ["add_years(Date(year: 2024, month: 2, day: 29), 1)"])

d("add_period", """Moves a `Date` by a `Period`. The years and months are added first, with the day clamped as in `add_months`, and then the days are added.

**Parameters**

- `d`: the `Date`.
- `p`: the `Period`, such as `Period(years: 1, months: 1, days: 5)`.

**Returns** the `Date` that `p` gives after `d`. The `+` and `-` operators do the same: `d + p` and `d - p`.""", ["add_period(Date(year: 2026, month: 1, day: 31), Period(years: 1, months: 1, days: 5))"])

d("days_between", """Counts the days from one `Date` to another. The result is negative when `b` is before `a`.

**Parameters**

- `a`: the first `Date`.
- `b`: the second `Date`.

**Returns** the number of days from `a` to `b`.""", ["days_between(Date(year: 2026, month: 1, day: 1), Date(year: 2026, month: 12, day: 25))"])

d("period_between", """Gives the `Period` from one `Date` to another, in whole years and months first and then days. The `-` operator on two `Date`s gives the same thing: `b - a`. The parts have the same sign, and the result is negative when `b` is before `a`.

**Parameters**

- `a`: the first `Date`.
- `b`: the second `Date`.

**Returns** the `Period` from `a` to `b`.""", ["period_between(Date(year: 2020, month: 3, day: 15), Date(year: 2026, month: 5, day: 10))"])

d("date_of", """Takes the date part of a `DateTime`.

**Parameters**

- `t`: the `DateTime`.

**Returns** its `Date`.""", ["date_of(DateTime(year: 2026, month: 12, day: 6, hour: 19, minute: 45))"])

d("time_of", """Takes the time-of-day part of a `DateTime`.

**Parameters**

- `t`: the `DateTime`.

**Returns** its `Time`.""", ["time_of(DateTime(year: 2026, month: 12, day: 6, hour: 19, minute: 45))"])

d("add_time", """Moves a `Time` by a `Duration`. A time of day does not wrap around midnight, so a result past midnight, or before it, is an `Err`. The `+` and `-` operators do the same arithmetic but abort instead of returning an `Err`.

**Parameters**

- `t`: the `Time`.
- `d`: the `Duration`, such as `90m`.

**Returns** `Ok` of the new `Time`, or an `Err` when it would pass midnight.""", ["add_time(Time(hour: 10, minute: 15), 90m)", "add_time(Time(hour: 23), 90m)"])

d("time_between", """Gives the `Duration` from one `Time` to another. The `-` operator on two `Time`s gives the same thing: `b - a`.

**Parameters**

- `a`: the first `Time`.
- `b`: the second `Time`.

**Returns** the `Duration` from `a` to `b`. It is negative when `b` is before `a`.""", ["time_between(Time(hour: 8), Time(hour: 17, minute: 30))"])
