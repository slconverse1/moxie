#!/usr/bin/env python3
"""Build the Spec reference page (docs/reference.md) and the term index the layout uses to link words in the
text to it (docs/_includes/terms.html).  Function signatures come from moxie/sigs.py, the checker's own table, so they cannot drift;
the one-line descriptions are written here.  Run: python3 tools/make_reference.py"""
import os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from moxie import sigs
from moxie import effects
sys.path.insert(0, os.path.join(ROOT, "tools"))
import make_libraries as ML

def _spec_titles():
    """section id -> heading text, from the Spec's own headings (links say the title, not the number)"""
    text = open(os.path.join(ROOT, "docs", "spec.md"), encoding="utf-8").read()
    return {m.group(3): m.group(2).strip() for m in re.finditer(r"^## (\S+?)\.? (.+?) \{#(s\w+)\}\s*$", text, re.M)}

SPEC_TITLES = _spec_titles()

# ---- keywords: name -> (description, spec section id)
HARD = [
 ("fn", "Declares a function, `fn name(params) Result = body`, or a function value.", "s10"),
 ("tuple", "Declares a tuple type with named fields.", "s7"),
 ("enum", "Declares an enum: a closed set of cases, each optionally carrying values.", "s7"),
 ("interface", "Declares an interface: the methods a type must have.", "s13"),
 ("impl", "Gives a type the methods of an interface (`impl Show for Point`).", "s13"),
 ("forward", "`forward fn` declares a function's signature ahead of its body, so earlier code can call it in a one-pass compile.", "s10"),
 ("inline", "`inline fn` marks a helper that is expanded where it is called; a helper that returns a stream must be one.", "s14"),
 ("fiber", "`fiber fn` declares a function that runs as its own fiber when started with `go`.", "s19"),
 ("import", "Brings in a package or some of its names.", "s5"),
 ("export", "Makes a name visible to the packages that import this one.", "s5"),
 ("internal", "Keeps a name visible inside its package but hidden from importers.", "s5"),
 ("using", "Puts a named value in scope for the code that follows, as in `using locale = Locale.DE_DE`.", "s6"),
 ("if", "Chooses between two expressions, `if c then a else b`, or between blocks.", "s1"),
 ("elif", "A further condition in an `if` chain.", "s1"),
 ("else", "The branch taken when no `if` or `elif` condition holds; also what a `for` loop yields when it ends without `break`.", "s1"),
 ("when", "Matches a value against patterns, one arm per pattern, and checks that every case is covered.", "s9"),
 ("select", "Waits on several channel, timer or future operations and runs the arm for the first that is ready.", "s18"),
 ("for", "Moxie's only loop: over a collection or range, or on a condition, and it can produce a value.", "s19"),
 ("while", "Reserved: writing it is an error that tells you to write `for`.", "s19"),
 ("in", "Separates the name from the collection in `for x in xs`, and tests membership.", "s19"),
 ("is", "Tests a value against a pattern and binds its names: `r is Ok(v)`.", "s9"),
 ("break", "Leaves the innermost loop, or the one named by a label; `break(value)` gives the loop a value.", "s20"),
 ("continue", "Skips to the next pass of a loop, or of the loop named by a label.", "s20"),
 ("return", "Leaves the function early with a value.", "s10"),
 ("daemon", "The main cycle of a server program, which runs until it is stopped.", "s17"),
 ("do", "Joins a one-line `for` header to its body, and opens a block that is itself an expression.", "s1"),
 ("go", "Starts a fiber: `go worker(args)` returns at once and the function runs concurrently.", "s19"),
 ("ref", "Marks a parameter that the function may rebind; the final value is copied back to the caller's variable.", "s10"),
 ("try_go", "Like `go`, but gives an Err (NO_SLOT) instead of waiting when the fiber function has no free slot.", "s19"),
 ("move", "Passes a resource to a new owner, so the old name can no longer use it.", "s21"),
 ("static", "Marks a function that belongs to a type and has no `self`, as in `static fn read(text String)`.", "s13"),
 ("and", "True when both sides are true; the right side is evaluated only if needed.", "s11"),
 ("or", "True when either side is true; the right side is evaluated only if needed.", "s11"),
 ("not", "Reverses a Bool.", "s11"),
 ("true", "The Bool value true.", "s6"),
 ("false", "The Bool value false.", "s6"),
 ("Self", "Inside an interface or impl, the type being described.", "s13"),
 ("self", "The receiver value inside a method.", "s13"),
 ("todo", "Stands for an expression of whatever type is expected, with an optional message; aborts if it runs.", "s2"),
]
SOFT = [
 ("end", "An optional line after a block that names the keyword that opened it, as in `end fn`.", "s1"),
 ("eval", "Opens an indented block of steps that are chained with `flat_map`.", "s25"),
 ("mutable", "Opens a block in which names may be updated in place and cannot leak out.", "s3"),
 ("deriving", "In a tuple or enum header, asks for generated methods such as `show`, `eq`, `ord` or `read`.", "s7"),
 ("delegate", "After a field's type, `delegate as D` names a field delegate: a tuple that runs its getter and setter on each read and write of that field.", "s7"),
 ("memo", "Before `type` on a type function, caches its results at compile time, as in `memo type Length[T] = when T ...`.", "s15"),
 ("decorate", "On the line above a `fn`, names the decorator functions that wrap it, as in `decorate log_calls`.", "s12"),
 ("protocol", "At the start of a top-level line, declares a three-party conversation with its roles and steps, as in `protocol Pay(Buyer, Seller, Bank)`.", "s18b"),
 ("decides", "After a role in a protocol, introduces the branches that role chooses from, as in `Bank decides`.", "s18b"),
 ("by", "After a field's type, names a storage delegate that decides where the field's value is kept, as in `level Double by Percent`.", "s7"),
 ("proxy", "After the target of an `impl ... for`, forwards the impl to a field: `proxy(field)`.", "s13"),
 ("closed", "A `select` arm that runs when a channel has been closed.", "s18"),
 ("canceled", "A `select` arm that runs when a cancel token has been set.", "s18"),
 ("wait", "At the start of a statement, waits for the fibers started below it, or for a cancel token.", "s19"),
 ("as", "Renames a name in an import.", "s5"),
 ("type", "Declares a type alias, an opaque type or a union: `type Id = Int`.", "s7"),
 ("alias", "Follows `type` to make a second name for a type.", "s7"),
 ("opaque", "Follows `type` to make a type whose inside is hidden from other packages.", "s7"),
 ("union", "Follows `type` to declare a type that is any one of several types.", "s7"),
 ("step", "After a range, gives the stride: `0..10 step 5`.", "s6"),
 ("seq", "After `|>`, begins a stream pipeline written one stage per line.", "s14"),
 ("init", "Opens an initializer block that runs when its package loads.", "s5"),
 ("lazy", "Marks a parameter that is evaluated each time the function reads it, and not at all if it never does.", "s10"),
 ("foreign", "Opens a block of declarations for functions in a C library.", "s21a"),
 ("pure", "Function modifier: the function has no effects.", "s15"),
 ("prints", "Function modifier: the function may print, and nothing else.", "s15"),
 ("parks", "Function modifier: the function may wait, for example on a channel or the network.", "s15"),
 ("impure", "Function modifier: the function may have any effect.", "s15"),
 ("tailrec", "Function modifier: the function must call itself only in tail position, so it runs in constant stack.", "s10"),
 ("invariant", "A line among a tuple's fields that states a condition every value of the tuple must satisfy.", "s10c"),
 ("update", "After `x.` and before `:`, builds a copy of `x` with some fields changed.", "s7"),
 ("test", "At the start of a statement, before a string, declares a test block.", "s24"),
 ("where", "States a condition on a type parameter, a parameter or a result.", "s10c"),
 ("yield", "Gives one value of a `for` comprehension.", "s14"),
 ("any", "In a type, before an interface name, means a value of any type that has that interface.", "s13"),
 ("unit", "Declares a unit of measure: `unit m`, or a multiple of other units, `unit km = 1000 m`.", "s6"),
]

# ---- types: name -> description
TYPES = [
 ("Int", "A whole number of the native width, signed; `Int[0..100]` restricts it to a range."),
 ("UInt", "A whole number of the native width, unsigned."),
 ("Int8", "A signed whole number of 8 bits, from -128 to 127; `Int16`, `Int32` and `Int64` are the wider ones."),
 ("Int16", "A signed whole number of 16 bits."),
 ("Int32", "A signed whole number of 32 bits."),
 ("Int64", "A signed whole number of 64 bits."),
 ("UInt8", "An unsigned whole number of 8 bits, from 0 to 255; `UInt16`, `UInt32` and `UInt64` are the wider ones."),
 ("UInt16", "An unsigned whole number of 16 bits."),
 ("UInt32", "An unsigned whole number of 32 bits."),
 ("UInt64", "An unsigned whole number of 64 bits."),
 ("Byte", "Another name for `UInt8`."),
 ("BigInt", "A signed whole number of `n` bits, written `BigInt[128]`, with `n` a multiple of 64; stored inline, never on the heap."),
 ("Float", "A 32-bit floating-point number."),
 ("Double", "A 64-bit floating-point number."),
 ("LongDouble", "The platform's extended-precision floating-point number."),
 ("Keyword", "A name that stands for itself, written with a `#`, as in `#pending`; interned, and it prints as written."),
 ("Decimal", "An exact base-ten number with a fixed scale, for money."),
 ("Bool", "true or false."),
 ("Char", "One Unicode scalar value, written `'a'`."),
 ("String", "Text, stored as UTF-8 and immutable."),
 ("Unit", "The type with one value, `()`, for a function that gives nothing back."),
 ("Duration", "A length of time, written `5s`, `250ms`, `1h`."),
 ("DateTime", "A calendar date and time of day."),
 ("Range", "A run of integers or characters, `1..5` or `0..<n`."),
 ("List", "An immutable sequence that shares structure when updated."),
 ("Array", "A fixed-size sequence of one type."),
 ("Set", "A collection of distinct values."),
 ("Dict", "A collection of key-value pairs."),
 ("Ring", "A fixed-capacity buffer that overwrites its oldest item when full."),
 ("Stream", "A lazy pipeline of values that runs when something consumes it."),
 ("Collection", "In a signature, any source of values: a List, Array, Set, Ring or Stream."),
 ("Option", "Some(value) or None: a value that may be absent."),
 ("Result", "Ok(value) or Err(error): the outcome of something that can fail."),
 ("Error", "The standard error value: a code and a message."),
 ("NonEmpty", "A list with a first item guaranteed, as `head` and `tail`."),
 ("Atom", "A shared cell whose value is replaced by `swap` and `reset`."),
 ("Future", "A value that will be supplied once, by `resolve` or `reject`."),
 ("Chan", "A channel between fibers; its read and write ends have separate owners."),
 ("Timer", "A resource that fires once or repeatedly after a duration."),
 ("Cancel", "A token that tells running fibers to stop."),
 ("Secret", "A value that cannot be printed or compared with `==`."),
 ("Io", "A readable and writable stream: a socket or a standard stream."),
 ("Listener", "A listening socket that gives connections through `accept`."),
 ("Gen", "A seeded source of values for property tests."),
]

# ---- functions: group -> (spec section, [(name, description)])
FUNCS = [
 ("Doubly-linked lists", "s14", [
  ("move_left", "A new DLList with the focus one element to the left, or an Err at the left end."),
  ("move_right", "A new DLList with the focus one element to the right, or an Err at the right end."),
  ("focus", "The element the focus is on, or an Err for an empty DLList."),
  ("replace_focus", "A new DLList with the focused element replaced."),
  ("insert_before", "A new DLList with an element added just left of the focus."),
  ("insert_after", "A new DLList with an element added just right of the focus."),
  ("remove_focus", "The removed element and the DLList without it."),
 ]),
 ("Streams and sequences", "s14", [
  ("map", "Applies a function to each item (`Result` and `Option` too: it changes the value inside)."),
  ("fmap", "Like `map`, but a List stays a List and an Array an Array."),
  ("filter", "Keeps the items for which a test is true."),
  ("filter_map", "Applies a function that gives an Option and keeps the values that are present."),
  ("take", "The first n items."), ("drop", "All but the first n items."),
  ("take_while", "Items from the start while a test holds."), ("drop_while", "Skips items from the start while a test holds."),
  ("take_last", "The last n items."), ("drop_last", "All but the last n items."),
  ("enumerate", "Pairs each item with its position, from 0."),
  ("zip", "Pairs the items of two sources, stopping at the shorter."), ("zip3", "Triples the items of three sources."),
  ("zip_with", "Combines the items of two sources with a function."), ("unzip", "Splits a source of pairs into two Lists."),
  ("sort", "Orders the items by `<`, keeping equal items in their order."), ("sort_by", "Orders the items by a key function."),
  ("reverse", "The items in the opposite order."),
  ("reduce", "Folds the items into one value, from a start value and a combining function."),
  ("reduce_right", "Like `reduce`, folding from the end."), ("scan", "Like `reduce`, but gives every running value."),
  ("collect", "Gathers a stream into a List."),
  ("sum", "Adds the items."), ("product", "Multiplies the items."), ("count", "How many items there are."),
  ("avg", "The mean of the items, as a Float; an Err for an empty source."),
  ("any", "True if the test holds for at least one item."), ("all", "True if the test holds for every item."),
  ("find", "The first item for which a test is true; an Err if there is none."),
  ("find_map", "The first present value a function gives; an Err if there is none."),
  ("position", "The position of the first item that passes a test; an Err if none does."),
  ("first", "The first item; an Err if empty."), ("last", "The last item; an Err if empty."),
  ("min_by", "The item with the smallest key; an Err if empty."), ("max_by", "The item with the largest key; an Err if empty."),
  ("partition", "Splits the items into those that pass a test and those that don't."),
  ("span", "Splits at the first item that fails a test."), ("split_at", "Splits after the first n items."),
  ("distinct", "Drops repeated items, keeping the first of each."), ("distinct_by", "Drops items whose key has been seen."),
  ("flatten", "Turns a source of sources into one source."), ("cycle", "Repeats a source forever."),
  ("repeat", "One value, forever."), ("iterate", "A seed, then the function applied again and again."),
  ("intersperse", "Puts a separator between items."),
  ("chunks", "Groups the items in Lists of n."), ("windows", "Every run of n neighbouring items."),
  ("group_by", "A Dict from key to the Lists of items with that key."),
  ("frequencies", "A Dict of how many times each item occurs."), ("count_by", "A Dict of how many items have each key."),
  ("transpose", "Turns rows into columns."), ("to_stream", "Treats any collection as a stream."),
 ]),
 ("Collections", "s8", [
  ("fold_all", "Combines the items of a collection with their Monoid."), ("fold_map", "Maps each item to a Monoid value, then combines them."),
  ("len", "The number of items in a collection, or of bytes in a String."),
  ("is_empty", "True when there are no items."),
  ("get", "The item at a key or position; an Err if absent."),
  ("get_or", "The value, or a default when it is absent or an Err."),
  ("contains", "True if a String contains a piece of text, or a collection an item."),
  ("keys", "The keys of a Dict."), ("values", "The values of a Dict."), ("items", "The (key, value) pairs of a Dict."),
  ("set", "A copy with the item at a position or key replaced."),
  ("remove", "A copy without a key or item."), ("remove_at", "A copy without the item at a position."),
  ("clear", "An empty collection of the same kind."), ("indices", "The range of valid positions."),
  ("join", "Makes one String of the items, with an optional separator."),
  ("replace", "A copy with the value at a data path replaced."), ("modify", "A copy with the value at a data path changed by a function."),
 ]),
 ("Numbers", "s6", [
  ("abs", "Absolute value."), ("min", "The smaller of two values."), ("max", "The larger of two values."),
  ("clamp", "Limits a value to a low and high bound, or to a range."), ("pow", "A number raised to a power."),
  ("sqrt", "Square root."), ("floor", "Rounds down to an Int."), ("ceil", "Rounds up to an Int."), ("round", "Rounds to the nearest Int."),
  ("finite", "Ok(x) when x is a finite number, an Err otherwise."),
  ("is_nan", "True for not-a-number."), ("is_inf", "True for infinity."), ("is_finite", "True for an ordinary number."),
  ("int_add", "Addition with an overflow mode: `Overflow.Wrap`, `Overflow.Saturate`, or `Overflow.Checked`, whose type sets the result type."), ("int_sub", "Subtraction with an overflow mode, as `int_add`."), ("int_mul", "Multiplication with an overflow mode, as `int_add`."), ("int_div", "Division with an overflow mode: `Overflow.Checked` gives a `Result` for a zero divisor or `MIN / -1`; `Wrap` and `Saturate` give an `Int`."), ("int_div", "Division with an overflow mode: `Overflow.Checked` gives a `Result` for a zero divisor or `MIN / -1`; `Wrap` and `Saturate` give an `Int`."),
  ("bit_and", "Bitwise and."), ("bit_or", "Bitwise or."), ("bit_xor", "Bitwise exclusive or."), ("bit_not", "Bitwise complement."),
  ("shl", "Shifts bits left."), ("shr", "Shifts bits right."),
  ("parse_number", "Reads a number from text, optionally in a locale's format; an Err if it isn't one."),
  ("random", "A Double in [0, 1)."), ("random_int", "An Int drawn uniformly from a range."), ("random_bytes", "n random bytes."),
  ("cast", "Converts a number to another numeric type, `cast[Double](n)`."),
  ("try_cast", "Like `cast`, but gives an Err (OUT_OF_RANGE) when the value does not fit."),
  ("wrap_to", "Converts to another width by keeping the low bits."),
  ("round_to", "Rounds a Decimal to a scale of n places, as in `round_to[2](x, #half_even)`; a `Mode` is `#half_even`, `#half_up` or `#down`."),
  ("div", "Divides Decimals to a scale and `Mode`; an Err for division by zero."),
 ]),
 ("Text", "s6", [
  ("upper", "Upper case."), ("lower", "Lower case."), ("trim", "Removes spaces from both ends."),
  ("chars", "The characters of a String."), ("graphemes", "The user-perceived characters of a String."),
  ("char_count", "How many characters."), ("grapheme_count", "How many user-perceived characters."),
  ("split", "Cuts a String at every separator."), ("split_once", "Cuts at the first separator; None if there is none."),
  ("starts_with", "True if the text begins with a prefix."), ("ends_with", "True if the text ends with a suffix."),
  ("strip_prefix", "The text without a prefix, or None if it doesn't start with it."),
  ("strip_suffix", "The text without a suffix, or None if it doesn't end with it."),
  ("pad_left", "Pads on the left to a width."), ("pad_right", "Pads on the right to a width."),
  ("replace_text", "Replaces every occurrence of one piece of text with another."),
  ("fmt", "Fills a template of `{}` slots with values."), ("try_fmt", "Like `fmt`, but gives an Err for a bad template."),
  ("show", "The printed form of a value, as a String."),
 ]),
 ("Results and options", "s16", [
  ("is_ok", "True for an Ok."), ("is_err", "True for an Err."),
  ("ok", "Turns a Result into an Option, dropping the error."), ("ok_or", "Turns an Option into a Result with a given error."),
  ("unwrap", "The value of an Ok; aborts on an Err."),
  ("map_ok", "Changes the value inside an Ok."), ("map_err", "Changes the error inside an Err."),
  ("or_else", "Tries a recovery function on an Err."), ("recover", "Turns an Err into a value with a function."),
  ("ensure", "Ok(()) when a condition holds, else Err(e)."), ("guard", "Ok(()) when a condition holds, else an Err with the code MISSING."),
  ("fail", "An Err with a code and optional message."),
  ("traverse", "Applies a Result-returning function to each item; stops at the first Err."),
  ("sequence", "Turns Results into one Result of a List; stops at the first Err."),
  ("validate", "Like `traverse`, but collects every error."), ("collect_errors", "Ok of all values, or Err of all errors."),
  ("partition_results", "Splits Results into the values and the errors."),
  ("map_all", "Combines two to six Results with a function, collecting all errors."),
  ("par_map_all", "Like `map_all`, with slow checks run in parallel."),
  ("non_empty", "Ok of a NonEmpty from a List, or an Err if it is empty."),
 ]),
 ("Values and types", "s7", [
  ("hash", "A hash code for a value."), ("index", "The position of an enum case in its declaration."),
  ("secret_eq", "Compares two secrets in constant time."),
 ]),
 ("Functions and combinators", "s25", [
  ("identity", "Gives its argument back."), ("const", "A function that always gives one value."),
  ("flip", "Swaps the order of a two-parameter function's arguments."), ("compose", "Joins functions into one; the last one runs first."),
  ("tap", "Calls a function on a value for its effect and gives the value back."),
 ]),
 ("Concurrency", "s18", [
  ("swap", "Changes an Atom's value with a function and gives the new value."), ("reset", "Sets an Atom's value."),
  ("swap_vals", "Like `swap`, giving (old, new)."), ("reset_vals", "Like `reset`, giving (old, new)."),
  ("compare_and_set", "Stores a new value only if the current value equals the expected one; gives true or false."),
  ("set_validator", "Installs a validator on an Atom; the current value must pass it."), ("get_validator", "Gives the Atom's validator as an Option."),
  ("unset_validator", "Removes the Atom's validator, so every value is accepted again."),
  ("try_swap", "Like `swap`, with an Err instead of an abort."), ("try_reset", "Like `reset`, with an Err instead of an abort."),
  ("read", "Reads the next value from a channel, or waits for a future."), ("write", "Sends a value on a channel."),
  ("close", "Closes a channel end, file or socket."),
  ("resolve", "Supplies a future's value."), ("reject", "Supplies a future's error."),
  ("cancel", "Sets a cancel token."), ("after", "A timer that fires once after a duration."),
  ("arm", "Starts a timer."), ("arm_every", "Starts a timer that fires repeatedly."), ("disarm", "Stops a timer."),
  ("sleep", "Waits for a duration."),
  ("race", "Runs two functions; gives the first result and cancels the other."),
  ("with_timeout", "Gives a function's result, or Err(TIMED_OUT) if time runs out."),
  ("par_map", "Maps in parallel, at most `limit` at once, keeping order."), ("par_traverse", "Like `par_map` for Result-returning functions."),
  ("retry", "Calls a function up to n times, waiting between tries."),
 ]),
 ("Time", "s21e", [
  ("now", "The current time as a Duration since the epoch."), ("monotonic", "A steadily increasing clock, for measuring."),
  ("millis", "A Duration in milliseconds."), ("nanos", "A Duration in nanoseconds."), ("seconds", "A Duration in seconds."),
  ("weekday", "1 for Monday to 7 for Sunday."), ("day_of_year", "1 to 366."), ("days_in_month", "Days in a month, leap years included."),
  ("iso", "A DateTime as ISO 8601 text."), ("format_time", "A DateTime as text, from a pattern."),
  ("parse_iso", "Reads ISO 8601 text."), ("parse_time", "Reads text with a pattern."),
  ("to_instant", "A DateTime as a Duration since the epoch."), ("to_utc", "A Duration as a UTC DateTime."),
  ("to_local", "A Duration as a DateTime in the system's zone."), ("to_zone", "A Duration as a DateTime in a named zone."),
 ]),
 ("Calendar", "s21e", [
  ("add_days", "A Date moved by a number of days."), ("add_months", "A Date moved by months, clamped to the month's end."),
  ("add_years", "A Date moved by years."), ("add_period", "A Date moved by a Period: months and years, then days."),
  ("days_between", "The number of days from one Date to another."), ("period_between", "The Period from one Date to another."),
  ("date_of", "The Date part of a DateTime."), ("time_of", "The Time part of a DateTime."),
  ("add_time", "A Time moved by a Duration, or an Err past midnight."), ("time_between", "The Duration from one Time to another."),
 ]),
 ("Files and paths", "s21c", [
  ("read_file", "A file's text."), ("write_file", "Writes text to a file."), ("make_dir", "Creates a directory and any missing parents; succeeds if it already exists."),
  ("remove_file", "Deletes a file; a directory gives IO_ERROR."), ("remove_dir", "Deletes an empty directory."), ("rename_path", "Moves a file or directory and replaces a file at the target."),
  ("list_dir", "The sorted names in a directory, as an Array[String]."), ("path_exists", "Ok(true) or Ok(false) for a path that does not exist; only a refusal is an Err."), ("file_info", "A FileInfo: kind (\"file\", \"dir\" or \"other\"), size in bytes, and is_file() and is_dir()."),
  ("path_join", "Joins path pieces."), ("path_name", "The last piece of a path."), ("path_parent", "A path without its last piece."),
  ("path_stem", "The file name without its extension."), ("path_ext", "The extension, without its dot; empty for none."),
  ("cwd", "The current directory."), ("temp_dir", "The temporary directory."), ("home_dir", "The user's home directory."),
 ]),
 ("Input and output", "s21b", [
  ("println", "Prints a value and a newline."), ("print", "Prints a value."),
  ("eprintln", "Prints a value and a newline on standard error."), ("eprint", "Prints a value on standard error."),
  ("flush", "Sends buffered output on."), ("read_line", "The next line of input, without its line end; an Err with CLOSED at the end of input."),
  ("read_all", "All the rest of the input."), ("stdin_lines", "The lines of standard input, as a stream."),
  ("lines", "The lines of a socket or file, as a stream."), ("read_bytes", "Up to n bytes."), ("write_bytes", "Writes bytes."),
  ("with_stdin", "Runs a function with given text as standard input."),
  ("raw_terminal", "Puts the terminal in raw mode."), ("read_key", "The next key pressed."),
 ]),
 ("Sockets and programs", "s21c", [
  ("listen", "Starts listening on a port."), ("accept", "Waits for a connection."), ("connect", "Opens a connection."),
  ("listen_tls", "Like `listen`, with TLS."), ("connect_tls", "Like `connect`, with TLS."), ("port_of", "The port a listener or socket uses."),
  ("bind_udp", "Opens a UDP socket."), ("send_to", "Sends one UDP datagram."), ("receive", "Waits for a UDP datagram."),
  ("spawn", "Starts another program."), ("wait_child", "Waits for it to end."), ("kill_child", "Stops it."),
  ("run_command", "Runs another program to the end and gives its output."),
  ("hostname", "This computer's name."), ("os_name", "The operating system's name."),
  ("wire_pair", "Two connected session endpoints."), ("wire_send", "Sends a value on a session endpoint."),
  ("wire_recv", "Receives a value on a session endpoint."), ("wire_close", "Closes a session endpoint."),
 ]),
 ("Testing and debugging", "s24", [
  ("assert", "Aborts if a condition is false."), ("assert_eq", "Aborts if two values differ."), ("assert_ne", "Aborts if two values are equal."),
  ("debug_assert", "An `assert` that a release build leaves out."), ("dbg", "Prints a value and where it came from, and gives the value back."),
  ("trace", "Prints a message with its place."),
  ("gen_int", "A generated Int between two bounds."), ("gen_bool", "A generated Bool."), ("gen_pick", "A generated pick from a List."),
 ]),
]
# signatures that the checker's table only approximates, or lacks
SIGS = {
 "const": "const[A, B](x A) (B) -> A", "index": "index[E](x E) Int", "hash": "hash[T](x T) Int",
 "compose": "compose[A](fs ...(A) -> A) (A) -> A",
 "read": "read[T](c ChanR[T]) Result[T, Error]\nread[T](f FutureR[T]) T",
 "cast": "cast[T Numeric, N Numeric](x N) T", "try_cast": "try_cast[T Numeric, N Numeric](x N) Result[T, Error]", "wrap_to": "wrap_to[T Numeric, N Numeric](x N) T",
 "round_to": "round_to[n](x Decimal, mode Mode) Decimal", "div": "div(a Decimal, b Decimal, scale Int, mode Mode) Result[Decimal, Error]",
 "split_once": "split_once(s String, sep String) Option[(String, String)]",
 "strip_prefix": "strip_prefix(s String, prefix String) Option[String]", "strip_suffix": "strip_suffix(s String, suffix String) Option[String]",
 "fmt": "fmt(template String, args...) String", "try_fmt": "try_fmt(template String, args...) Result[String, Error]",
 "non_empty": "non_empty[T](xs List[T]) Result[NonEmpty[T], Error]",
 "fold_all": "fold_all[T Monoid](xs Collection[T]) T", "fold_map": "fold_map[T, M Monoid](f (T) -> M, xs Collection[T]) M",
 "secret_eq": "secret_eq[T](a Secret[T], b Secret[T]) Bool", "show": "show[T](x T) String",
 "par_map": "par_map[T, U](f (T) -> U, xs Collection[T], limit: Int) List[U]",
 "par_traverse": "par_traverse[T, U, E](f (T) -> Result[U, E], xs Collection[T], limit: Int) Result[List[U], E]",
 "race": "race[T](f (Cancel) -> T, g (Cancel) -> T) T", "tap": "tap[T, U](x T, f (T) -> U) T",
}
# ---- the data types, grouped for the top of the reference page (every type and keyword literal appears in exactly one group)
DATA_GROUPS = [
 ("Numbers", ["Int", "UInt", "Int8", "Int16", "Int32", "Int64", "UInt8", "UInt16", "UInt32", "UInt64", "Byte", "BigInt", "Float", "Double", "LongDouble", "Decimal"]),
 ("Units of measure", ["unit"]),
 ("Keyword literals", ["Keyword"]),
 ("Booleans, characters and text", ["Bool", "Char", "String"]),
 ("Durations and ranges", ["Duration", "Range"]),
 ("Tuples and enums", ["tuple", "enum"]),
 ("Collections", ["List", "Array", "Set", "Dict", "Ring", "Collection"]),
 ("Missing values and failures", ["Option", "Result", "Error"]),
 ("Other types", ["Unit", "DateTime", "NonEmpty", "Secret", "Stream", "Atom", "Future", "Chan", "Timer", "Cancel", "Io", "Listener", "Gen"]),
]
CONCEPTS = {}   # prose words -> spec section; filled in the layout script

def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def md_inline(s):          # backtick spans to <code>
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", esc(s))

def load_sigs():
    d = {}
    for line in sigs.SRC.splitlines():
        m = re.match(r"fn (\w+)(.*?)( = 0)?$", line)
        if m: d.setdefault(m.group(1), []).append(m.group(1) + m.group(2))
    return d

def full_sig(name, S):
    """The complete signature lines for a function, as `fn name[T](params) Result`: the checker's table, with the placeholder
    error parameter `E` written as Error where no argument fixes it, and the interface bounds the checker enforces."""
    if name in SIGS:
        lines = SIGS[name].split("\n")
    else:
        lines = S.get(name) or [name + "(…)"]
    out = []
    for ln in lines:
        m = re.match(r"(\w+)\[([^\]]*(?:\[[^\]]*\][^\]]*)*)\](\(.*)$", ln)
        if m and name not in SIGS:
            params = [x.strip() for x in re.split(r",\s*(?![^\[]*\])", m.group(2))]
            rest = m.group(3)
            args = rest[:rest.index(")") + 1] if ")" in rest else rest
            if "E" in params and not re.search(r"\bE\b", args):
                params.remove("E")
                rest = re.sub(r"\bE\b", "Error", rest)
                ln = name + ("[" + ", ".join(params) + "]" if params else "") + rest
        out.append("fn " + ln)
    bound = {"sort": ("T", "Ordered"), "min": ("T", "Ordered"), "max": ("T", "Ordered"), "distinct": ("T", "Equatable")}
    if name in bound:
        v, i = bound[name]
        out = [re.sub(r"\[%s\b" % v, "[%s %s" % (v, i), l, count=1) if "[%s" % v in l else l for l in out]
    if name == "contains":
        out = [l.replace("contains[T]", "contains[T Equatable]") for l in out]
    return "\n".join(out)

def effect_line(name):
    e = effects.BUILTIN.get(name); need = effects.NEEDS.get(name)
    bits = []
    if name in effects.EXEMPT: bits.append("Effect: prints, but is allowed in any code")
    elif e: bits.append("Effect: " + e)
    if need: bits.append("Needs permission: " + need.replace("platform:", ""))
    return " · ".join(bits)

HIT_BLOCK = """<style>
dl.ref dt.hit code { text-decoration: underline; text-decoration-thickness: 2px; text-underline-offset: 3px; }
</style>
<script>
(function () {
  function mark() {
    var old = document.querySelectorAll("dl.ref dt.hit");
    for (var i = 0; i < old.length; i++) old[i].classList.remove("hit");
    var id = decodeURIComponent(location.hash.slice(1));
    var el = id ? document.getElementById(id) : null;
    if (el && el.tagName === "DT" && el.parentNode && el.parentNode.classList.contains("ref")) el.classList.add("hit");
  }
  window.addEventListener("hashchange", mark);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mark); else mark();
})();
</script>"""


CASES = ["Ok", "Err"]
CONSTANTS = ["Double.INF", "Double.NAN", "Int.MAX", "Int.MIN"]
ERROR_CODES = ["ErrorCode.ABANDONED", "ErrorCode.BAD_ENCODING", "ErrorCode.BAD_FORMAT", "ErrorCode.CLOSED", "ErrorCode.DENIED", "ErrorCode.IO_ERROR", "ErrorCode.MISSING", "ErrorCode.NO_SLOT", "ErrorCode.NOT_FOUND", "ErrorCode.OUT_OF_RANGE", "ErrorCode.TIMED_OUT", "ErrorCode.TOO_LONG", "ErrorCode.TOO_SHORT"]
TUPLES_ENUMS = ["All", "Any", "Connection", "Date", "FileChange", "FileInfo", "FileMode", "Key", "Locale", "Max", "Min", "Output", "Packet", "Period", "Product", "Sum", "Time"]
VALUES = ["args", "env", "stderr", "stdin", "stdout"]

def build():
    sp = ""
    S = load_sigs()
    name = "moxie"
    out = ["---", "layout: default", "toc: true", "terms: false", "refpage: true"]
    out += ['title: "%s Spec · keywords, types, and functions"' % name.capitalize(), "---", ""]
    out.append(HIT_BLOCK)
    out.append("")
    entries = []   # (sort name, order, id, tag, description, signature or None, section id)
    for n, d, sec in HARD: entries.append((n, 0, "kw-" + n, "hard keyword", d, None, sec))
    for n, d, sec in SOFT: entries.append((n, 0, "kw-" + n, "soft keyword", d, None, sec))
    for n, d in TYPES: entries.append((n, 1, "ty-" + n, "type", d, None, None))
    index_fn = []
    for title, sec, items in FUNCS:
        for n, d in items:
            entries.append((n, 2, "fn-" + n, "function", d, full_sig(n, S), sec)); index_fn.append(n)
    entries.sort(key=lambda e: (e[0].lower(), e[1], e[0]))
    letters = sorted({e[0][0].lower() for e in entries})
    kinds = {n for n, _, _ in HARD} | {n for n, _, _ in SOFT}
    cats = sorted(FUNCS, key=lambda f: f[0].lower())
    libs = [r for r in ML.LIBS if r[0].startswith("fp-")]
    standalone = [r for r in ML.LIBS if not r[0].startswith("fp-")]
    prelude_fn = {n for _, _, items in FUNCS for n, _ in items}
    prelude_ty = {n for n, _ in TYPES}
    prelude_other = {n for n in prelude_env_names() if n not in prelude_fn and n not in prelude_ty}
    spec_home = spec_sections(os.path.join(ROOT, "docs", "spec.md"))
    prelude = sorted(prelude_fn | prelude_ty | prelude_other, key=str.lower)

    # the index: a traditional list of links to each part of this page
    letters_bar = '<div class="az" aria-label="Jump to a letter">' + "".join(
        ('<a href="#%s">%s</a>' % (c, c) if c in letters else '<span>%s</span>' % c) for c in "abcdefghijklmnopqrstuvwxyz") + "</div>"
    out.append("# Spec reference: keywords, types, and functions")
    out.append("")
    out.append("This is part of the [%s Spec](%sspec.html). Every keyword, type and prelude function, in one alphabetical list: use the letters at the top of the alphabetical list to jump. Each word in the [Mixer’s Guide](learn/) and [the intro](index.html) links to its entry here. A parameter written `Collection[T]` takes any source of `T` values: a `List`, `Array`, `Set`, `Ring` or `Stream`. Where a name has several signatures, each is listed. A line starting `Effect:` says what a call does (prints, parks to wait, uses the system, or uses a resource); a function with no such line is pure. `Needs permission:` names what the program must be allowed to reach ([Permissions](spec.html#s19d)). A type parameter written `T Ordered` must have that interface, and `Error` in a result is the standard error value." % (name.capitalize(), sp))
    out.append("")
    # 1. the index first; then functions by name: the alphabetical listing, with its letters at the top
    out.append("")
    out.append("## Index {#index}")
    out.append("")
    out.append('<ol class="index">')
    out.append('<li><a href="#by-name">Functions by name</a>: every keyword, type and function, A to Z</li>')
    out.append('<li><a href="#by-category">Functions by category</a>')
    out.append('<ol type="a">')
    for title, _sec, _items in cats:
        out.append('<li><a href="#cat-%s">%s</a></li>' % (slug(title), title))
    out.append("</ol></li>")
    out.append('<li><a href="#data-types">Data types</a></li>')
    out.append('<li><a href="#prelude">Prelude</a>: every name the prelude provides')
    out.append('<ol type="a">')
    for title, n in [("Functions", len(prelude_fn)), ("Types", len(prelude_ty)), ("Cases", len(CASES)), ("Constants", len(CONSTANTS)),
                     ("Error codes", len(ERROR_CODES)), ("Tuples and enums", len(TUPLES_ENUMS)), ("Values", len(VALUES)),
                     ("Other functions", len(prelude_other - set(CASES) - set(CONSTANTS) - set(ERROR_CODES) - set(TUPLES_ENUMS) - set(VALUES)))]:
        out.append('<li><a href="#pre-%s">%s</a> (%d)</li>' % (slug(title), title, n))
    out.append('<li><a href="#prelude-notes">Notes on prelude names</a></li>')
    out.append("</ol></li>")
    out.append('<li><a href="#libraries">Libraries</a>: Functional programming, a folder of packages</li>')
    out.append('<li><a href="#standalone-packages">Standalone packages</a>: packages outside any library</li>')
    out.append('<li><a href="#keywords">Keywords</a></li>')
    out.append("</ol>")
    out.append("")
    out.append("## Functions by name {#by-name}")
    out.append("")
    out.append('<div class="byname" markdown="1">')   # the A-Z bar and the listing sit together under this heading
    out.append("")
    out.append(letters_bar)
    out.append("")

    cur = None
    for n, _, eid, tag, d, sg, sec in entries:
        c = n[0].lower()
        if c != cur:
            if cur is not None: out.append("</dl>"); out.append("")
            out.append("## %s {#%s}" % (c.upper(), c)); out.append(""); out.append('<dl class="ref">'); cur = c
        nm = ('<a href="ref/%s.html"><code>%s</code></a>' % (n, esc(n))) if tag == "function" else "<code>%s</code>" % esc(n)
        out.append('<dt id="%s">%s <span class="tag">%s</span></dt>' % (eid, nm, tag))
        link = ' <a href="spec.html#%s">%s</a>' % (sec, SPEC_TITLES.get(sec, sec)) if sec else ""
        eff = effect_line(n) if tag == "function" else ""
        if tag == "function": link += ' <a href="ref/%s.html">Full description</a>' % n
        # signature first, so its parameter names are on the page before the description that uses them
        out.append("<dd>%s%s%s%s</dd>" % (('<code class="sig">%s</code><br><br>' % esc(sg)) if sg else "", md_inline(d), link,
                                            ('<br><span class="eff">%s</span>' % esc(eff)) if eff else ""))
    out.append("</dl>"); out.append("")
    out.append("</div>"); out.append("")   # the A-Z bar is sticky only inside this section

    # 2. functions by category
    out.append("## Functions by category {#by-category}")
    out.append("")
    out.append("The prelude functions grouped by what they do. Each name links to its entry in the alphabetical list above.")
    out.append("")
    for title, _sec, items in cats:
        out.append("### %s {#cat-%s}" % (title, slug(title)))
        out.append("")
        out.append('<p class="topic">' + ", ".join('<a href="#fn-%s"><code>%s</code></a>' % (n, esc(n))
                   for n in sorted((n for n, _ in items), key=str.lower)) + "</p>")
        out.append("")

    # 3. data types
    out.append("## Data types {#data-types}")
    out.append("")
    out.append("Every type and keyword literal, grouped by what it is for. Each name links to its entry in the alphabetical list above.")
    out.append("")
    for title, names in DATA_GROUPS:
        out.append("### %s" % title)
        out.append("")
        out.append('<p class="topic">' + ", ".join('<a href="#%s-%s"><code>%s</code></a>' % ("kw" if n in kinds else "ty", n, esc(n)) for n in names) + "</p>")
        out.append("")

    # 4. prelude: every name the prelude provides, in small alphabetical groups
    out.append("## Prelude {#prelude}")
    out.append("")
    out.append("Every name the prelude provides, in small groups, each A to Z. Functions and types link to their entries; the other names link to the spec section that describes them.")
    out.append("")
    def prelude_link(n):
        c = "<code>%s</code>" % esc(n)
        if n in prelude_fn: return '<a href="#fn-%s">%s</a>' % (n, c)
        if n in prelude_ty: return '<a href="#ty-%s">%s</a>' % (n, c)
        if n in PRELUDE_NOTE_IDS: return '<a href="#pn-%s">%s</a>' % (n, c)
        if n in spec_home: return '<a href="%sspec.html#%s">%s</a>' % (sp, spec_home[n], c)
        return c
    def group(title, names, note=""):
        names = sorted(names, key=str.lower)
        out.append("### %s (%d) {#pre-%s}" % (title, len(names), slug(title)))
        out.append("")
        if note: out.append(note); out.append("")
        out.append('<p class="topic">' + ", ".join(prelude_link(n) for n in names) + "</p>")
        out.append("")
    cats_titles = [t for t, _, _ in cats]
    out.append("### Functions (%d) {#pre-functions}" % len(prelude_fn))
    out.append("")
    out.append("The prelude functions are listed by category: " + ", ".join('<a href="#cat-%s">%s</a>' % (slug(t), t) for t in sorted(cats_titles, key=str.lower)) + ".")
    out.append("")
    group("Types", prelude_ty)
    group("Cases", CASES)
    group("Constants", CONSTANTS)
    group("Error codes", ERROR_CODES)
    group("Tuples and enums", TUPLES_ENUMS)
    group("Values", VALUES)
    group("Other functions", prelude_other - set(CASES) - set(CONSTANTS) - set(ERROR_CODES) - set(TUPLES_ENUMS) - set(VALUES))

    # the prelude names that no spec section describes
    out.append("## Notes on prelude names {#prelude-notes}")
    out.append("")
    out.append("Prelude names the spec does not describe on its own.")
    out.append("")
    out.append('<dl class="ref">')
    for n, sig, d in sorted(PRELUDE_NOTES, key=lambda r: r[0].lower()):
        out.append('<dt id="pn-%s"><code>%s</code></dt>' % (n, esc(sig)))
        out.append("<dd>%s</dd>" % md_inline(d))
    out.append("</dl>")
    out.append("")

    # 5. libraries: Functional programming, its packages in alphabetical order
    out.append("## Libraries {#libraries}")
    out.append("")
    out.append("Functional programming is the one library: a folder of packages, each imported by name, such as `import (state, reader) from fp`. Each page lists its functions with signatures and descriptions.")
    out.append("")
    for slug_, title, src, _lesson, note in sorted(libs, key=lambda r: r[1].lower()):
        count = len(ML.entries(os.path.join(ML.STD, src))[1])
        tag = " (%s)" % note if note else ""
        out.append("- [%s](%s%s.html): %d declared names%s." % (title, "libraries/", slug_, count, tag))
    out.append("")

    # 6. standalone packages: packages outside any library, in alphabetical order
    out.append("## Standalone packages {#standalone-packages}")
    out.append("")
    out.append("Packages that are not part of a library, each imported by name, such as `import stats`. Each page lists its functions with signatures and descriptions.")
    out.append("")
    for slug_, title, src, _lesson, note in sorted(standalone, key=lambda r: r[1].lower()):
        count = len(ML.entries(os.path.join(ML.STD, src))[1])
        tag = " (%s)" % note if note else ""
        out.append("- [%s](%s%s.html): %d declared names%s." % (title, "libraries/", slug_, count, tag))
    out.append("")

    # 7. keywords
    out.append("## Keywords {#keywords}")
    out.append("")
    out.append("Hard keywords are never usable as names. Soft keywords are special in one position only and are legal names elsewhere. Each name links to its entry in the alphabetical list above.")
    out.append("")
    for title, group in (("Hard keywords (%d)" % len(HARD), HARD), ("Soft keywords (%d)" % len(SOFT), SOFT)):
        out.append("### %s" % title)
        out.append("")
        names = sorted((n for n, _, _ in group), key=str.lower)
        out.append('<p class="topic">' + ", ".join('<a href="#kw-%s"><code>%s</code></a>' % (n, esc(n)) for n in names) + "</p>")
        out.append("")
    missing = sorted(n for n in set(S) - set(index_fn) if not n.startswith("_"))   # `_` names are internal steps, not for users
    return "\n".join(out) + "\n", missing

def prelude_env_names():
    """Every name the prelude environment binds that the Mixer can use: not the interpreter's __ names, nor bin_build."""
    from moxie import interp
    internal = {"bin_build"}   # the target of the Bin(...) form: the parser writes the call, the Mixer never does
    return {n for n in interp.Interp().prelude.vars if not n.startswith("_") and n not in internal}   # `_` names are internal

def spec_sections(path):
    """name -> the id of the first spec section whose text names it in backticks."""
    found, sec = {}, None
    for line in open(path, encoding="utf-8"):
        m = re.match(r"^#+ .*\{#(\w+)\}\s*$", line)
        if m: sec = m.group(1); continue
        if sec is None: continue
        for w in re.findall(r"`([A-Za-z_][A-Za-z_0-9]*)(?=[`(])", line):   # a name in backticks, bare or called
            found.setdefault(w, sec)
    return found

PRELUDE_NOTES = [
    ("Max", "Max(value)", "A tuple wrapping one value, for taking the largest. `Max(a).combine(Max(b))` keeps the larger; it is a `Semigroup` when the value is `Ordered`, so `fold_all` over `Max` values gives the maximum."),
    ("Min", "Min(value)", "A tuple wrapping one value, for taking the smallest. `Min(a).combine(Min(b))` keeps the smaller; it is a `Semigroup` when the value is `Ordered`."),
    ("Sum", "Sum(value)", "A tuple wrapping one value, for adding. `Sum(a).combine(Sum(b))` gives `Sum(a + b)`; it is a `Monoid` when the value is `Addable`, with `Sum(0)` as its empty value."),
    ("Output", "Output(code, stdout, stderr)", "The result of `run_command`: the program's exit code (`code`, an `Int`) and what it wrote to its standard output and standard error, as `String`s. It is the `Ok` value of `Ok(Output(...))`."),
    ("Int.MAX", "Int.MAX", "The largest `Int`, 9223372036854775807 on a 64-bit build. Integer arithmetic past it aborts."),
    ("Int.MIN", "Int.MIN", "The smallest `Int`, -9223372036854775808 on a 64-bit build."),
    ("Double.INF", "Double.INF", "Positive infinity, the IEEE 754 result of overflow or of dividing a positive number by zero. Prints as `INF`."),
    ("Double.NAN", "Double.NAN", "Not a number, the IEEE 754 result of `0.0 / 0.0`. It equals nothing, itself included; test with `is_nan`. Prints as `NAN`."),
    ("copy", "copy(x)", "Turns a slice view into an owned value, so it can be returned or kept. It is for GC off only: with GC on a slice is already an ordinary value, and `copy` aborts."),
    ("sample", "sample[T](g)", "Draws one value of type `T` from a generator `g`, in the same way `forall` does, for use in tests and examples. The type comes in brackets; it aborts when the type has no generator."),
]
PRELUDE_NOTE_IDS = {n for n, _, _ in PRELUDE_NOTES}

def slug(title):
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")

def main():
    for _ in (False,):
        text, missing = build()
        p = os.path.join(ROOT, "docs", "reference.md")
        open(p, "w").write(text)
        if missing: print("no description for:", " ".join(missing))
    kws = sorted({n for n, _, _ in HARD} | {n for n, _, _ in SOFT})
    # (soft and hard keyword names don't clash; a name that is both a keyword and a function, such as any, lists both)
    fns = sorted({n for _, _, items in FUNCS for n, _ in items})
    tys = sorted(n for n, _ in TYPES)
    inc = "<script>window.MOXIE_TERMS=%s;</script>\n" % __import__("json").dumps({"kw": kws, "fn": fns, "ty": tys}, separators=(",", ":"))
    open(os.path.join(ROOT, "docs", "_includes", "terms.html"), "w").write(inc)
    print("keywords %d, types %d, functions %d" % (len(kws), len(tys), len(fns)))

if __name__ == "__main__":
    main()
