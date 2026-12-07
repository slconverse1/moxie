"""The arithmetic operators on the calendar types (Date, Time, DateTime, Period, Duration).

Each entry is (operator, left type, right type) -> the result type. The checker reads the result type
(moxie/check_facts.py), and the runtime does the arithmetic (moxie/system.py cal_binop), so the two
cannot disagree. Only these pairs are operators; every other mix of calendar types is an error.
"""
CAL_OPS = {
    ("+", "Date", "Period"): "Date",
    ("+", "Period", "Date"): "Date",
    ("-", "Date", "Period"): "Date",
    ("-", "Date", "Date"): "Period",
    ("+", "Time", "Duration"): "Time",
    ("+", "Duration", "Time"): "Time",
    ("-", "Time", "Duration"): "Time",
    ("-", "Time", "Time"): "Duration",
    ("+", "DateTime", "Duration"): "DateTime",
    ("+", "Duration", "DateTime"): "DateTime",
    ("-", "DateTime", "Duration"): "DateTime",
    ("-", "DateTime", "DateTime"): "Duration",
}
