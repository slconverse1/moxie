---
layout: default
learn: true
title: "Properties, field delegates, storage delegates, and proxies · Moxie Mixer’s Guide"
---
# 74. Properties, field delegates, storage delegates, and proxies

In the Spec: [Interfaces and `impl` blocks](../spec.html#s13)
{: .specref}

Four features let a field do more than hold a value. A *property* runs code when it is read or written. A *field delegate* adds the same behavior to many fields. A *storage delegate* changes where the field's value is kept. A *proxy* hands a whole interface to a field, so a type does everything the field does except what you override.

## Properties

A property reads and writes like a field (`a.balance`, `a.balance = 5`), but it can run code when it is read or written. You declare it in a tuple, written like a field with the word `property` in front, and add accessors underneath only when you need them:

```moxie
tuple Account
  owner String
  property balance Int = 0
    priv set(value)
      assert(value >= 0)
      field = value
    did_set(old)
      println("balance ${old} -> ${field}")

impl Account
  fn deposit(ref self, n Int) Unit
    balance = balance + n

a = Account(owner: "Ann", balance: 5)
ref a.deposit(3)

println(a.balance)
```
**Output:**

```
balance 5 -> 8
8
```

A property with no accessors is a stored field, and `= 0` is its initial value, as for a field. The accessors are `get`, `set(value)`, `will_set(new)`, and `did_set(old)`, indented under the property.

- Inside an accessor, `field` is the stored value: a getter can return it, and a setter stores with `field = value`.
- A bare `get` or `set` with no body means "the default one", so `priv set` keeps the default setter but makes it private to the tuple's own `impl` blocks.
- The constructor runs a value you pass through the setter, so `Account(owner: "Ann", balance: -1)` aborts.
- `did_set` runs only when a write changes the value, and never at construction.
- `will_set(new)` runs just before such a write is stored, with the value on offer, while `field` still holds the old one. The order is `will_set`, then `set`, then `did_set`. It can't veto a write, so validation belongs in `set`.
- Outside a property's own accessors, a bare `balance` in an `impl` goes through the property, as `a.balance` does, so the tuple's own methods can't skip the check.

### A setter that can fail

A setter can reject a value by returning a `Result`. You write the return type after the parameter, and moxie makes a function `set_NAME` that returns the changed tuple, or the `Err`:

```moxie
tuple Account
  owner String
  property balance Int = 0
    set(value Int) Result[Unit, Error]
      if value < 0
        fail(1, "negative")
      else
        field = value
        Ok(())

when Account(owner: "Ann", balance: 5)
  Err(e) -> println("rejected")

  Ok(a) ->
    when a.set_balance(-1)
      Ok(b) -> println("changed")
      Err(e) -> println("rejected, still ${a.balance}")
    when a.set_balance(9)
      Ok(b) -> println("${b.balance}, was ${a.balance}")
      Err(e) -> println("rejected")
```
**Output:**

```
rejected, still 5
9, was 5
```

The original is never touched, as with any value. Because a write can fail, `a.balance = 9` is a compile error on such a property, and the constructor is a `Result` too (`Account(owner: "Ann", balance: -1)` is an `Err`). A `priv set` can't return a `Result`, since `set_balance` is public.

### Computed properties

A property that stores nothing is a computed one:

```moxie
tuple Rect deriving show
  width Int
  height Int
  property area Int
    get
      width * height
    set(value)
      width = value / height

r = Rect(width: 3, height: 4)

println("${r.area} ${r}")

r.area = 24

println("${r.width} ${r.area}")
```
**Output:**

```
12 Rect(width: 3, height: 4)
6 24
```

A property has storage unless it has a `get` body that never uses `field`. `area` has none: it isn't in the tuple's layout, it isn't printed or compared, and it can't have an `= value`. A computed property may have a setter, which writes the other fields. A property that does store a value must store it in its setter (the compiler reports a setter that never uses `field`). Callers can't tell a property from a field.

### `lazy` and `static` properties

`lazy` computes a value once, on its first read. It works for a property and for a local binding. A `static` property belongs to the type and is read through it:

```moxie
tuple Report
  data List[Int]
  lazy property total Int
    get
      data |> sum()
  static property title String = "Weekly"

r = Report(data: List(4, 5, 6))

println("${Report.title}: ${r.total} ${r.total}")

r.data = List(10, 20)

println(r.total)

lazy size = len(r.data) * 100

println("${size}")
```
**Output:**

```
Weekly: 15 15
30
200
```

The expression of a `lazy` property or binding must be pure, because it runs whenever the first read happens, so the compiler rejects one that prints or reads a channel. The result is kept in the value you hold, and `r.data = ...` builds a new value whose cache is empty, which is why the second `r.total` is recomputed. This is different from [a `lazy` parameter](69-eager-and-lazy-evaluation.html), which re-runs its argument on every read. A static property is read-only: it takes an `= value` or a `get` body, and shared state that changes belongs in an Atom.

### Properties in interfaces

An interface lists a property the way it lists a field. A field, a property, or a field delegate satisfies it, and callers write `x.name` in every case:

```moxie
interface Named
  name String

interface Wallet
  property balance Int
    get
    set
tuple Person
  given String
  family String
  property name String
    get
      "${given} ${family}"

tuple Purse
  property balance Int = 0

impl Named for Person
impl Wallet for Purse

fn greet[T Named](x T) String
  "Hello, ${x.name}"

println(greet(Person(given: "Ada", family: "Lovelace")))
```
**Output:**

```
Hello, Ada Lovelace
```

`name String` asks for something readable. `property balance Int` with `get` and `set` underneath asks for something readable and writable (with neither line, it asks for both). `impl Named for T` is a compile error when `T` has no field or property of that name, or its type differs, or it is read-only where the interface asks for `set`.

### Watching a property

When the tuple is held in [an Atom](24-atoms-and-futures.html), other code can watch a property, with as many listeners as it likes, such as a database handler and a GUI handler:

```moxie
tuple Account deriving show
  owner String
  property balance Int = 0

fn save_row(old Int, new Int) Unit
  println("db: ${old} -> ${new}")

shared = Atom[Account](Account(owner: "Ann"))
db = shared.on_change(balance, save_row)
ui = shared.balance +% fn (old Int, new Int) Unit
  println("ui: ${new}")

\swap(shared, (a) -> Account(owner: a.owner, balance: 5))
shared.off_change(ui)
\swap(shared, (a) -> Account(owner: a.owner, balance: 5))
\swap(shared, (a) -> Account(owner: a.owner, balance: 9))
shared.balance -% db
\swap(shared, (a) -> Account(owner: a.owner, balance: 1))

println(@shared)
```
**Output:**

```
db: 0 -> 5
ui: 5
db: 5 -> 9
Account(owner: "Ann", balance: 1)
```

`on_change(shared, balance, handler)` calls `handler(old, new)` whenever a write through the Atom changes `balance`, in the order the handlers subscribed and after the type's own `did_set`. Writing the same value calls nobody. It returns a token, and `off_change(shared, token)` removes the handler. `shared.balance +% handler` and `shared.balance -% token` mean the same two things.

A handler's [closure](../fp.html#closure) copies what it captures, so it acts through effects: it prints, writes to a channel, or swaps another Atom. A property has room for 8 observers, and `property[16] balance Int` gives it 16. A subscription beyond the limit aborts. Only properties can be watched, not plain fields.

Mistakes with properties: a setter that never stores into `field`, an `= value` on a property that stores nothing, `did_set` or `will_set` on a computed property, writing to a static or computed-only property, a `priv set` written from outside the tuple's `impl`, a `lazy` expression that prints, `on_change` on a plain field, and a property declared on the same line as a one-line tuple (a property goes on its own line).

## Field delegates

A field delegate adds behavior to a field's reads and writes, and lets you write that behavior once and reuse it on many fields. Kotlin programmers know the idea as a property delegate (`by`), and Swift programmers as a property wrapper. Use a property when the rule belongs to one field, and a delegate when the same rule belongs to many.

A field delegate adds no indirection of its own: its state replaces the field in the layout, and every call is specialized and inlined. What you pay is the delegate's own code, such as the clamp below on every write. A field delegate is a declared tuple with one field of the field's type, and it implements `FieldHandler[T]`:

```moxie
tuple Percent
  value Int

impl FieldHandler[Int] for Percent
  fn get_value(self) Int
    value
  fn set_value(ref self, new_value Int) Unit
    value = if new_value < 0 then 0 elif new_value > 100 then 100 else new_value
tuple Gauge
  level Int delegate as Percent

g = Gauge(level: 150)

println("${g.level}")

g.level = -20

println("${g.level}")
```
**Output:**

```
100
0
```

The constructor runs `150` through the field delegate, so it clamps at creation, and each write does too.

A setter may also reject a value by returning a `Result`, as in `fn set_value(ref self, new_value Int) Result[Unit, Error]`. Then `Gauge(level: -1)` is a `Result[Gauge, Error]`, and the compiler rejects `g.level = x`, because a field write has nowhere to put a failure. Moxie generates `g.set_level(x)` instead, which returns the changed `Gauge` or the `Err`, as for a property with a `Result` setter.

Mistakes: a field delegate on an enum payload or a local (only declared tuple fields), and a field delegate in a tuple used as a `Dict` key.

## Storage delegates

A field delegate changes how a field's value is read and written. A *storage delegate* changes where the value is kept. A field names one with `by`, as in `level Double by Percent`. The storage delegate is a type with `impl Storage[T, R]`, where `T` is the field's type and `R` is the stored form. Its static `encode` turns the value into the stored form and `decode` turns it back:

```moxie
tuple Percent
  hundredths Int16

impl Storage[Double, Int16] for Percent
  static fn encode(v Double) Int16
    cast[Int16](round(v * 100.0))
  static fn decode(r Int16) Double
    cast[Double](r) / 100.0

tuple Meter deriving show
  level Double by Percent

println(Meter(level: 2.555))
```
**Output:**

```
Meter(level: 2.56)
```

A write or a construction encodes the value, so a stored value reads back in its stored form, here rounded to two places. The layout sizes the field by the stored type, `Int16`, not by `Double`.

A field can have both a field delegate and a storage delegate. The field delegate's rule runs first on a write, and then the storage delegate stores the result. So the field delegate must hold only the stored value: one field, of the field's type.

```moxie
tuple Clamp
  value Int

impl FieldHandler[Int] for Clamp
  fn get_value(self) Int
    value
  fn set_value(ref self, new_value Int) Unit
    value = if new_value < 0 then 0 elif new_value > 100 then 100 else new_value

tuple Small
  stored Int16

impl Storage[Int, Int16] for Small
  static fn encode(v Int) Int16
    cast[Int16](v)
  static fn decode(r Int16) Int
    cast[Int](r)

tuple Gauge deriving show
  level Int delegate as Clamp by Small

println(Gauge(level: 150))
```
**Output:**

```
Gauge(level: 100)
```

A storage delegate can also keep its value in a resource, such as an atom. It then has `load` and `save`, which name the atom. A read calls `load` and `decode` every time, and a write calls `encode` and then `save`. So each read sees the latest value, and the tuple keeps nothing for the field:

```moxie
cell = Atom(0)

tuple Counter

impl Storage[Int, Int16] for Counter
  static fn encode(v Int) Int16
    cast[Int16](v)
  static fn decode(r Int16) Int
    cast[Int](r)
  static fn load() Int16
    cast[Int16](@cell)
  static fn save(r Int16) Unit
    store =
      fn(_ Int) Int
        cast[Int](r)

    swap(cell, store)
    ()

tuple Hits deriving show
  n Int by Counter

h = Hits(n: 5)
nine =
  fn(_ Int) Int
    9

swap(cell, nine)

println(h.n)
```
**Output:**

```
9
```

Because reading the field uses the atom, a `pure fn` may not read such a field. A `lazy` field can't have a storage delegate either, because a lazy field is computed on its first read, and a storage delegate stores the value at write.

A field delegate can combine with external state too, as in `delegate as Clamp` with `by Counter`. A write runs the field delegate's setter first, then `encode` and `save`. A read runs `load` and `decode` first, then the field delegate's getter. So the clamp applies to the value that reaches the atom, and reads return the clamped value. Here a `Gauge` clamps its level to 0 through 100, and the level lives in the atom:

```moxie
cell = Atom(0)

tuple Clamp
  value Int

impl FieldHandler[Int] for Clamp
  fn get_value(self) Int
    value
  fn set_value(ref self, new_value Int) Unit
    value = if new_value < 0 then 0 elif new_value > 100 then 100 else new_value

tuple Counter

impl Storage[Int, Int16] for Counter
  static fn encode(v Int) Int16
    cast[Int16](v)
  static fn decode(r Int16) Int
    cast[Int](r)
  static fn load() Int16
    cast[Int16](@cell)
  static fn save(r Int16) Unit
    store =
      fn(_ Int) Int
        cast[Int](r)

    swap(cell, store)
    ()

tuple Gauge deriving show
  level Int delegate as Clamp by Counter

g = Gauge(level: 150)

println(g.level)
println(@cell)

g.level = -20

println(g.level)
println(@cell)

set_to =
  fn(_ Int) Int
    42

swap(cell, set_to)

println(g.level)
```
**Output:**

```
100
100
0
0
42
```

The clamp runs before the value reaches the atom, so the atom never holds 150 or -20. The last line shows that a change to the atom is seen by the next read.

A database can hold the state too, but a storage delegate's `load` and `save` can't wait on it. A database call waits for the disk, and `load` and `save` must finish at once, so a call to the database from them stops the program. The usual pattern is to keep the value in an atom, which `load` and `save` use, and to move it to and from the database in the program's own code. Here the program reads the level when it starts and writes it back when it's done:

```moxie
conn = Connection.memory()?
\sql(conn)
  CREATE TABLE settings (name TEXT, level INTEGER)
\sql(conn)
  INSERT INTO settings VALUES ('volume', 4)

fn read_level(c Connection) Result[(level Int), Error]
  rows = sql(c)
    SELECT level FROM settings WHERE name = 'volume'
  rows? |> first()

fn write_level(c Connection, level Int) Result[Unit, Error]
  \sql(c)
    UPDATE settings SET level = $level WHERE name = 'volume'
  Ok(())

cache = Atom(0)
start_level = read_level(conn)?.level
set_to =
  fn(_ Int) Int
    start_level

swap(cache, set_to)

tuple Volume

impl Storage[Int, Int] for Volume
  static fn encode(v Int) Int
    v
  static fn decode(r Int) Int
    r
  static fn load() Int
    @cache
  static fn save(r Int) Unit
    store =
      fn(_ Int) Int
        r

    swap(cache, store)
    ()

tuple Player
  level Int by Volume

p = Player(level: 7)

println(p.level)

p.level = 9
\write_level(conn, @cache)?

println(read_level(conn)?.level)
```
**Output:**

```
7
9
```

The database is read once, at the start, and written once, at the end. Between those, the field's value lives in the atom, so the program sees its own writes right away.

## Proxies

Sometimes a type should do everything another value does, except for a method or two. Writing a forwarding method for each of the rest is boilerplate, and it goes stale when the interface grows. A **proxy** gives the whole interface to a field and leaves you to write only what differs. Kotlin programmers know it as class delegation. It is not the same as a field delegate, which gives one field its reads and writes.

```moxie
interface Printer
  fn print_message(self, msg String) Unit,
  fn print_status(self) Unit

tuple Console
  prefix String

impl Printer for Console
  override fn print_message(self, msg String) Unit
    println("${self.prefix}: ${msg}")

  override fn print_status(self) Unit
    println("${self.prefix} is ready")

tuple Logger
  printer Console
  calls Int

impl Printer for Logger proxy(printer)
  override fn print_message(self, msg String) Unit
    println("log: ${self.calls} earlier calls")

    self.printer.print_message(msg)

l = Logger(printer: Console(prefix: "console"), calls: 2)
l.print_message("hello")
l.print_status()
```
**Output:**

```
log: 2 earlier calls
console: hello
console is ready
```

The header `impl Printer for Logger proxy(printer)` says that `Logger` is a `Printer` by handing it to its `printer` field. `print_message` is written out, so it runs the logging and then calls the field. `print_status` isn't, so the compiler writes it for you, and it calls `self.printer.print_status()`. If the interface later gains another method, the proxy has it at once. With no methods to override, leave the block off: `impl Printer for Logger proxy(printer)` alone is enough.

The field can hold a concrete type with its own `impl`, or an `any Printer`. A proxy forwards plain methods, and it says why when it can't forward one: a `static` member (there's no value to call it on), a method that changes its receiver, a method that mentions `Self` in its signature (it would be the field's type, not yours), and a generic method. Write those in the block yourself.

The interface has to be declared in the same file, because the compiler needs its method list. `Show` can be proxied too (`impl Show for Pet proxy(dog)`), because the compiler knows its one method, and an interface from an imported package works too. The compiler also checks the field: the name has to be a real field, and a field whose type is declared in the file has to implement the interface.

Mistakes: `proxy` in an `impl` with no `for`, naming a field that doesn't exist or that doesn't implement the interface, and expecting a proxy to forward a `static` or `Self` method.

## What to remember

- `property` adds accessors (`get`, `set`, `will_set`, `did_set`) to one field; `field` is the stored value inside them.
- A setter that returns a `Result` makes `set_NAME` and a `Result` constructor.
- `lazy` computes once; `static property` belongs to the type; properties can be watched through an Atom.
- A field delegate (`delegate as Percent`) shares one rule across many fields.
- A storage delegate (`by Percent`) decides how a field is stored; `lazy` fields cannot have one.
- `impl I for T proxy(field)` forwards the whole interface to a field except what you write.

---

[← Types that compute](47-types-that-compute.html) · [Contents](./) · [Refined parameters: proofs in the signature →](49-refined-parameters.html)
