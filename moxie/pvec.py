"""A persistent vector: a 32-way trie with a tail, the same shape as Clojure's PersistentVector.

Every update returns a new vector. Only the nodes on the path to the changed leaf are copied; the rest of
the tree is shared with the old vector. Nodes are Python lists of up to 32 entries and are never changed
after they are built, so two vectors can share any of them safely.

`get` and `set` take O(log32 n) steps, `append` is amortised O(1) (the tail is copied, at most 32 entries).
"""

B = 5
W = 1 << B
MASK = W - 1


class PVec:
    __slots__ = ("cnt", "shift", "root", "tail")

    def __init__(self, cnt=0, shift=B, root=None, tail=None):
        self.cnt = cnt
        self.shift = shift
        self.root = [] if root is None else root
        self.tail = [] if tail is None else tail

    def __len__(self):
        return self.cnt

    def _tailoff(self):
        return 0 if self.cnt < W else ((self.cnt - 1) >> B) << B

    def get(self, i):
        if not 0 <= i < self.cnt:
            raise IndexError(i)
        if i >= self._tailoff():
            return self.tail[i & MASK]
        node = self.root
        level = self.shift
        while level > 0:
            node = node[(i >> level) & MASK]
            level -= B
        return node[i & MASK]

    def set(self, i, x):
        if not 0 <= i < self.cnt:
            raise IndexError(i)
        if i >= self._tailoff():
            tail = list(self.tail)
            tail[i & MASK] = x
            return PVec(self.cnt, self.shift, self.root, tail)
        return PVec(self.cnt, self.shift, _doset(self.shift, self.root, i, x), self.tail)

    def append(self, x):
        cnt = self.cnt
        if cnt - self._tailoff() < W:
            return PVec(cnt + 1, self.shift, self.root, self.tail + [x])
        # the full tail becomes a leaf of the tree
        leaf = self.tail
        shift = self.shift
        if (cnt >> B) > (1 << shift):
            root = [self.root, _new_path(shift, leaf)]
            shift += B
        else:
            root = _push_tail(cnt, shift, self.root, leaf)
        return PVec(cnt + 1, shift, root, [x])

    def to_list(self):
        out = []
        _collect(self.root, self.shift, out, self._tailoff())
        out.extend(self.tail)
        return out

    @classmethod
    def of(cls, xs):
        return cls.from_list(list(xs))

    @classmethod
    def from_list(cls, xs):
        """Build the vector in one pass: full leaves of W elements, then the tree bottom-up. The tail holds the last 1..W."""
        xs = list(xs)
        n = len(xs)
        if n == 0:
            return cls()
        tailoff = ((n - 1) >> B) << B
        tail = xs[tailoff:]
        nodes = [xs[i:i + W] for i in range(0, tailoff, W)]
        shift = B
        while len(nodes) > W:
            nodes = [nodes[i:i + W] for i in range(0, len(nodes), W)]
            shift += B
        return cls(n, shift, nodes, tail)


def _new_path(level, node):
    if level == 0:
        return node
    return [_new_path(level - B, node)]


def _push_tail(cnt, level, parent, leaf):
    # `cnt` is the count before the append; the leaf holds indices cnt-W .. cnt-1
    subidx = ((cnt - 1) >> level) & MASK
    ret = list(parent)
    if level == B:
        node = leaf
    elif subidx < len(parent):
        node = _push_tail(cnt, level - B, parent[subidx], leaf)
    else:
        node = _new_path(level - B, leaf)
    if subidx < len(parent):
        ret[subidx] = node
    else:
        ret.append(node)
    return ret


def _doset(level, node, i, x):
    ret = list(node)
    if level == 0:
        ret[i & MASK] = x
    else:
        sub = (i >> level) & MASK
        ret[sub] = _doset(level - B, node[sub], i, x)
    return ret


def _collect(node, level, out, limit):
    """Append the leaves under `node` to `out`, in order, stopping at index `limit` (the tail's start)."""
    if level == 0:
        out.extend(node)
        return
    for child in node:
        _collect(child, level - B, out, limit)
