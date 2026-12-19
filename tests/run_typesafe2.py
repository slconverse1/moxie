"""Compile-time safety, round 5: multiple dispatch, generics, inferred tuple conversion, overrides, |> and hs pipelines,
shapes, goroutines, multicast handlers, field delegates, type-level programming, error propagation, collections, pattern
matching. "R" = `check` must reject, "A" = must pass `check` and run without aborting.  Run: python3 tests/run_typesafe2.py"""
import os, re, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src, cmd):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    try:
        r = subprocess.run([sys.executable, "-m", "moxie", cmd, f.name], cwd=ROOT, capture_output=True, timeout=60)
        rc, out = r.returncode, (r.stdout + r.stderr).decode()
    except subprocess.TimeoutExpired:
        rc, out = -9, "TIMEOUT"
    os.unlink(f.name)
    return rc, out

CASES = [
 # --- multiple dispatch
 ("md-missing-combo", "R", r'''
tuple Ball(x Int)
tuple Wall(x Int)
fn collide(a Ball, b Ball) Bool = true
println(collide(Ball(x: 1), Wall(x: 2)))
'''),
 ("md-combo-ok", "A", r'''
tuple Ball(x Int)
tuple Wall(x Int)
fn collide(a Ball, b Ball) Bool = true
fn collide(a Ball, w Wall) Bool = false
println(collide(Ball(x: 1), Wall(x: 2)))
'''),
 ("md-union-reaches-missing", "R", r'''
tuple Ball(x Int)
tuple Wall(x Int)
union type Shape = Ball | Wall
fn collide(a Ball, b Ball) Bool = true
fn collide(a Ball, w Wall) Bool = false
s Shape = Ball(x: 1)
println(collide(s, s))
'''),
 ("md-union-all-covered-ok", "A", r'''
tuple Ball(x Int)
tuple Wall(x Int)
union type Shape = Ball | Wall
fn collide(a Ball, b Ball) Bool = true
fn collide(a Ball, w Wall) Bool = false
fn collide(w Wall, b Ball) Bool = false
fn collide(w Wall, v Wall) Bool = false
s Shape = Ball(x: 1)
println(collide(s, s))
'''),
 ("md-wrong-arity", "R", r'''
tuple Ball(x Int)
fn hit(a Ball) Bool = true
println(hit(Ball(x: 1), Ball(x: 2)))
'''),
 # --- generics
 ("gen-result-used-as-int", "R", r'''
fn first[T](xs List[T]) T = xs(0)
println(first(List(1, 2)) + "a")
'''),
 ("gen-result-used-ok", "A", r'''
fn first[T](xs List[T]) T = xs(0)
println(first(List(1, 2)) + 1)
'''),
 ("gen-two-args-clash", "R", r'''
fn same[T](a T, b T) Bool = true
println(same(1, "a"))
'''),
 ("gen-two-args-ok", "A", r'''
fn same[T](a T, b T) Bool = true
println(same(1, 2))
'''),
 ("gen-explicit-type-wrong", "R", r'''
fn first[T](xs List[T]) T = xs(0)
println(first[String](List(1, 2)))
'''),
 ("gen-explicit-type-ok", "A", r'''
fn first[T](xs List[T]) T = xs(0)
println(first[Int](List(1, 2)) + 1)
'''),
 ("gen-return-not-T", "R", r'''
fn id[T](x T) Int = x
println(id(1))
'''),
 # --- inferred tuple conversion
 ("tup-conv-field-type", "R", r'''
tuple P(x Int, y Int)
fn f(p P) Int = p.x
println(f((x: 1, y: "a")))
'''),
 ("tup-conv-missing-field", "R", r'''
tuple P(x Int, y Int)
fn f(p P) Int = p.x
println(f((x: 1)))
'''),
 ("tup-conv-extra-field", "R", r'''
tuple P(x Int, y Int)
fn f(p P) Int = p.x
println(f((x: 1, y: 2, z: 3)))
'''),
 ("tup-conv-ok", "A", r'''
tuple P(x Int, y Int)
fn f(p P) Int = p.x
println(f((x: 1, y: 2)))
'''),
 ("tup-conv-union-ok", "A", r'''
tuple A(x Int)
tuple B(x Int, y Int)
union type U = A | B
fn g(u U) Int = 1
println(g((x: 1, y: 2)))
'''),
 ("tup-conv-union-ambiguous", "R", r'''
tuple A(x Int)
tuple B(x Int)
union type U = A | B
fn g(u U) Int = 1
println(g((x: 1)))
'''),
 ("tup-conv-untyped-lambda-field", "R", r'''
tuple H(f (Int) -> Int)
fn run(h H) Int = h.f(1)
println(run((f: (a) -> a)))
'''),
 # --- overrides
 ("ov-missing-keyword", "R", r'''
interface S
  fn a(self) Int
tuple Q(v Int)
impl S for Q
  fn a(self) Int = 1
println(Q(v: 1).a())
'''),
 ("ov-ok", "A", r'''
interface S
  fn a(self) Int
tuple Q(v Int)
impl S for Q
  override fn a(self) Int = 1
println(Q(v: 1).a())
'''),
 ("ov-no-matching-member", "R", r'''
interface S
  fn a(self) Int
tuple Q(v Int)
impl S for Q
  override fn a(self) Int = 1
  override fn b(self) Int = 2
println(Q(v: 1).a())
'''),
 ("ov-wrong-return", "R", r'''
interface S
  fn a(self) Int
tuple Q(v Int)
impl S for Q
  override fn a(self) String = "x"
println(Q(v: 1).a())
'''),
 # --- |> pipelines
 ("pipe-stage-arg-type", "R", r'''
fn inc(s String) String = s + "!"
xs = List(1, 2)
println(xs |> map(inc) |> collect())
'''),
 ("pipe-stage-ok", "A", r'''
fn inc(n Int) Int = n + 1
xs = List(1, 2)
println(xs |> map(inc) |> collect())
'''),
 ("pipe-unknown-stage", "R", r'''
xs = List(1, 2)
println(xs |> nosuch() |> collect())
'''),
 ("pipe-no-terminal", "R", r'''
fn inc(n Int) Int = n + 1
xs = List(1, 2)
println(xs |> map(inc))
'''),
 # --- hs{...} sequences
 ("hs-ok", "A", r'''
println(hs{(_ + 1) <$> Some(1)})
'''),
 ("hs-type-clash", "R", r'''
println(hs{(_ + 1) <$> Some("a")})
'''),
 ("hs-outside-group", "R", r'''
println(Some(1) <$> Some(2))
'''),
 # --- shapes
 ("shape-ok", "A", r'''
shape Sized
  fn len(self) Int
fn size(s Sized) Int = s.len()
println(size("abc"))
println(size(List(1, 2)))
'''),
 ("shape-missing-member", "R", r'''
shape Sized
  fn len(self) Int
tuple Q(v Int)
fn size(s Sized) Int = s.len()
println(size(Q(v: 1)))
'''),
 ("shape-wrong-signature", "R", r'''
shape Sized
  fn len(self) Int
tuple Q(v Int)
fn len(self) String = "x"
fn size(s Sized) Int = s.len()
println(size(Q(v: 1)))
'''),
 ("shape-dict-ok", "A", r'''
shape Sized
  fn len(self) Int
fn size(s Sized) Int = s.len()
println(size(Dict("a" -> 1, "b" -> 2)))
'''),
 ("shape-impl-redundant", "R", r'''
shape Sized
  fn len(self) Int
tuple Q(v Int)
impl Sized for Q
  override fn len(self) Int = self.v
fn size(s Sized) Int = s.len()
println(size(Q(v: 4)))
'''),
 # --- goroutines and channels
 ("go-use-after-move", "R", r'''
fiber fn producer(out ChanW[Int]) Unit
  \write(out, 1)
rx, tx = Chan[Int][1]()
go producer(move tx)
\write(tx, 2)
'''),
 ("go-wrong-arg-type", "R", r'''
fiber fn producer(out ChanW[Int], n Int) Unit
  \write(out, n)
rx, tx = Chan[Int][1]()
go producer(move tx, "x")
'''),
 ("go-ok", "A", r'''
fiber fn producer(out ChanW[Int], n Int) Unit
  \write(out, n)
  close(out)
rx, tx = Chan[Int][2]()
go producer(move tx, 5)
for v in rx
  println(v + 1)
'''),
 ("go-recv-wrong-type", "R", r'''
fiber fn producer(out ChanW[String]) Unit
  \write(out, "s")
rx, tx = Chan[Int][1]()
go producer(move tx)
'''),
 # --- multicast handlers (one value, many functions)
 ("mc-ok", "A", r'''
handlers = List((x Int) -> x + 1, (x Int) -> x * 2)
for h in handlers
  println(h(3))
'''),
 ("mc-mixed-signatures", "R", r'''
handlers = List((x Int) -> x + 1, (x String) -> x)
for h in handlers
  println(h(3))
'''),
 ("mc-call-arity", "R", r'''
handlers = List((x Int) -> x + 1)
for h in handlers
  println(h(1, 2))
'''),
 # --- field delegates
 ("fd-ok", "A", r'''
tuple Percent
  value Int
impl FieldHandler[Int] for Percent
  fn get_value(self) Int
    value
  fn set_value(ref self, new_value Int) Unit
    value = if new_value < 0 then 0 elif new_value > 100 then 100 else new_value
tuple Pct
  level Int delegate as Percent
g = Pct(level: 150)
println("${g.level}")
'''),
 ("fd-assign-wrong-type", "R", r'''
tuple Percent
  value Int
impl FieldHandler[Int] for Percent
  fn get_value(self) Int
    value
  fn set_value(ref self, new_value Int) Unit
    value = if new_value < 0 then 0 elif new_value > 100 then 100 else new_value
tuple Pct
  level Int delegate as Percent
p = Pct(level: 10)
p.level = "x"
'''),
 # --- type-level programming
 ("tl-without-missing-key", "R", r'''
tuple R2(a Int, b String)
x = R2(a: 1, b: "s")
y = without(x, "zzz")
println(y)
'''),
 ("tl-without-ok", "A", r'''
tuple R2(a Int, b String)
x = R2(a: 1, b: "s")
y = without(x, "b")
println(y.a)
'''),
 # --- error propagation with ?
 ("err-question-in-int-fn", "R", r'''
fn g() Result[Int, String] = Ok(1)
fn f() Int
  x = g()?
  x
println(f())
'''),
 ("err-question-type-ok", "A", r'''
fn g() Result[Int, String] = Ok(1)
fn f() Result[Int, String]
  x = g()?
  Ok(x + 1)
println(f())
'''),
 ("err-question-error-type-clash", "R", r'''
fn g() Result[Int, String] = Ok(1)
fn f() Result[Int, Int]
  x = g()?
  Ok(x)
println(f())
'''),
 # --- collections
 ("col-array-mixed", "R", r'''
xs Array[Int][2] = Array(1, "a")
println(xs(0))
'''),
 ("col-dict-key-type", "R", r'''
d = Dict("a" -> 1)
println(d(2))
'''),
 ("col-set-add-wrong", "R", r'''
s = Set(1, 2)
println(s + "x")
'''),
 ("col-ok", "A", r'''
d = Dict("a" -> 1)
s = Set(1, 2)
xs = List(1, 2)
println(xs(1) + s.len())
'''),
 # --- pattern matching
 ("pm-wrong-pattern-type", "R", r'''
x = 5
if x is "a"
  println(1)
'''),
 ("pm-bool-on-int", "R", '\nx = 5\nwhen x\n  true -> println(1)\nelse println(2)\n'),
 ("pm-ok", "A", r'''
union type IS = Int | String
fn f(x IS) String
  when x
    n@Int -> "int"
    s@String -> "str"
println(f(3))
'''),
 ("pm-missing-arm", "R", r'''
union type IS = Int | String
fn f(x IS) String
  when x
    n@Int -> "int"
println(f(3))
'''),
]

fails = []
for name, want, src in CASES:
    rc, out = run(src, "check")
    if want == "R":
        ok = rc != 0 and "error" in out and not re.search(r"syntax error: (expected|unexpected|found)", out)
    else:
        r2, o2 = run(src, "run")
        ok = rc == 0 and r2 == 0 and "abort" not in o2
        out = out + o2
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  {out.strip()[:200]!r}"))
    if not ok:
        fails.append(name)
print(f"{len(fails)} of {len(CASES)} failed")
sys.exit(1 if fails else 0)
