"""Persistent maps for Dict and Set (GC on).

`PMap` is a hash array mapped trie: 32-way nodes, each level taking five bits of the key's hash. Updates copy
only the nodes on the path to the change. Keys that share a full hash share a bucket. Nodes are never changed
after they are built, so old maps stay valid.

`PDict` keeps insertion order as the spec requires: `index` maps each key to its position, `order` is a
persistent vector of (key, value) entries in insertion order, and a removed entry becomes TOMB. A replaced
key keeps its position. When more than half of the entries are TOMB, the map is rebuilt.
"""
from .pvec import PVec

MASK64 = (1 << 64) - 1
class _Missing:
    def __repr__(self):
        return "MISSING"


MISSING = _Missing()
TOMB = object()

# entries in a node: None | (LEAF, hash, key, value) | (SUB, hash_unused, node) | (BUCKET, hash, [(key, value), ...])
LEAF, SUB, BUCKET = 0, 1, 2


def _hash(k):
    return hash(k) & MASK64


def _pair(shift, a, b):
    """A node holding the two entries `a` and `b`, whose hashes differ."""
    node = [None] * 32
    ia = (a[1] >> shift) & 31
    ib = (b[1] >> shift) & 31
    if ia != ib:
        node[ia] = a
        node[ib] = b
    else:
        node[ia] = (SUB, 0, _pair(shift + 5, a, b))
    return node


def _assoc(node, shift, h, k, v):
    """(new node, added): `added` is True when the key was not there before."""
    idx = (h >> shift) & 31
    new = list(node)
    e = node[idx]
    if e is None:
        new[idx] = (LEAF, h, k, v)
        return new, True
    tag = e[0]
    if tag == LEAF:
        if e[2] is k or e[2] == k:
            new[idx] = (LEAF, h, k, v)
            return new, False
        if e[1] == h:
            new[idx] = (BUCKET, h, [(e[2], e[3]), (k, v)])
            return new, True
        new[idx] = (SUB, 0, _pair(shift + 5, e, (LEAF, h, k, v)))
        return new, True
    if tag == SUB:
        sub, added = _assoc(e[2], shift + 5, h, k, v)
        new[idx] = (SUB, 0, sub)
        return new, added
    # BUCKET
    if e[1] == h:
        pairs = list(e[2])
        for j, (k2, _v2) in enumerate(pairs):
            if k2 is k or k2 == k:
                pairs[j] = (k, v)
                new[idx] = (BUCKET, h, pairs)
                return new, False
        pairs.append((k, v))
        new[idx] = (BUCKET, h, pairs)
        return new, True
    new[idx] = (SUB, 0, _pair(shift + 5, e, (LEAF, h, k, v)))
    return new, True


def _lookup(node, shift, h, k):
    while node is not None:
        e = node[(h >> shift) & 31]
        if e is None:
            return MISSING
        tag = e[0]
        if tag == LEAF:
            return e[3] if (e[2] is k or e[2] == k) else MISSING
        if tag == SUB:
            node = e[2]
            shift += 5
            continue
        if e[1] != h:
            return MISSING
        for k2, v2 in e[2]:
            if k2 is k or k2 == k:
                return v2
        return MISSING
    return MISSING


def _dissoc(node, shift, h, k):
    """(new node or None when empty, removed): `removed` is True when the key was there."""
    idx = (h >> shift) & 31
    e = node[idx]
    if e is None:
        return node, False
    new = list(node)
    tag = e[0]
    if tag == LEAF:
        if not (e[2] is k or e[2] == k):
            return node, False
        new[idx] = None
    elif tag == SUB:
        sub, removed = _dissoc(e[2], shift + 5, h, k)
        if not removed:
            return node, False
        new[idx] = None if sub is None else (SUB, 0, sub)
    else:
        if e[1] != h:
            return node, False
        pairs = [(k2, v2) for k2, v2 in e[2] if not (k2 is k or k2 == k)]
        if len(pairs) == len(e[2]):
            return node, False
        if not pairs:
            new[idx] = None
        elif len(pairs) == 1:
            new[idx] = (LEAF, h, pairs[0][0], pairs[0][1])
        else:
            new[idx] = (BUCKET, h, pairs)
    if all(x is None for x in new):
        return None, True
    return new, True


class PMap:
    """An immutable hash map from keys to values: `set` and `remove` return a new map."""
    __slots__ = ("root", "cnt")

    def __init__(self, root=None, cnt=0):
        self.root = root
        self.cnt = cnt

    def __len__(self):
        return self.cnt

    def get(self, k):
        if self.root is None:
            return MISSING
        return _lookup(self.root, 0, _hash(k), k)

    def set(self, k, v):
        h = _hash(k)
        root = [None] * 32 if self.root is None else self.root
        new, added = _assoc(root, 0, h, k, v)
        return PMap(new, self.cnt + (1 if added else 0))

    def remove(self, k):
        if self.root is None:
            return self
        new, removed = _dissoc(self.root, 0, _hash(k), k)
        if not removed:
            return self
        return PMap(new, self.cnt - 1)


class PDict:
    """An ordered persistent dict: `set` and `remove` return a new dict, and iteration gives insertion order."""
    __slots__ = ("index", "order", "live")

    def __init__(self, index=None, order=None, live=0):
        self.index = PMap() if index is None else index
        self.order = PVec() if order is None else order
        self.live = live

    def __len__(self):
        return self.live

    def get(self, k):
        pos = self.index.get(k)
        if pos is MISSING:
            return MISSING
        return self.order.get(pos)[1]

    def set(self, k, v):
        pos = self.index.get(k)
        if pos is not MISSING:
            return PDict(self.index, self.order.set(pos, (k, v)), self.live)
        n = len(self.order)
        return PDict(self.index.set(k, n), self.order.append((k, v)), self.live + 1)

    def remove(self, k):
        pos = self.index.get(k)
        if pos is MISSING:
            return self
        index = self.index.remove(k)
        order = self.order.set(pos, TOMB)
        live = self.live - 1
        dead = len(order) - live
        if dead > 32 and dead > live:
            return PDict.from_pairs(self.items_of(order))
        return PDict(index, order, live)

    def items(self):
        return [e for e in self.order.to_list() if e is not TOMB]

    def items_of(self, order):
        return [e for e in order.to_list() if e is not TOMB]

    @classmethod
    def from_pairs(cls, pairs):
        d = cls()
        for k, v in pairs:
            d = d.set(k, v)
        return d
