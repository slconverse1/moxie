"""Projection of a three-party protocol to each role's local view (see the spec, section 18b).

A local view is a list of actions, in the order the role takes them:
  ("send", peer, type)              this role sends a value of `type` to `peer`
  ("recv", peer, type)              this role receives a value of `type` from `peer`
  ("select", peers, branches, key)  this role decides: it first sends each branch's label to each of `peers`, then the
                                    branch's actions. `branches` is [(label, actions)]; `key` is the choice's position.
  ("offer", chooser, branches, key) another role decides: this role first receives the label from `chooser`, then the
                                    actions of that branch.
A branch that does not involve this role has no actions for it, but a role that is not the chooser still follows the
branch label, so every role sees every choice.
"""
from .ast import ProtoMsg, ProtoChoice


def project(steps, role, roles, prefix=()):
    """The local view of `role` for the list of protocol `steps`; `roles` is the protocol's three roles. A choice node
    carries its key: the position of the step in the protocol (the same key in every role's view)."""
    out = []
    for idx, st in enumerate(steps):
        key = prefix + (idx,)
        if st.__class__ is ProtoMsg:
            if st.sender == role:
                out.append(("send", st.receiver, st.type))
            elif st.receiver == role:
                out.append(("recv", st.sender, st.type))
        elif st.__class__ is ProtoChoice:
            branches = [(label, project(body, role, roles, key + (bi,))) for bi, (label, body, _) in enumerate(st.branches)]
            if st.chooser == role:
                peers = [r for r in roles if r != role]
                out.append(("select", peers, branches, key))
            else:
                out.append(("offer", st.chooser, branches, key))
    return out


def views(pd):
    """{role: local view} for every role of protocol declaration `pd`."""
    return {r: project(pd.steps, r, pd.roles) for r in pd.roles}


LABEL = "#label"        # the type of a branch label: it is sent before each branch, and it carries no value


def choice_keys(steps, prefix=(), labels=None):
    """{key: [branch labels]} for every choice in `steps`, with the same keys as `project` gives."""
    labels = {} if labels is None else labels
    for idx, st in enumerate(steps):
        key = prefix + (idx,)
        if st.__class__ is ProtoChoice:
            labels[key] = [label for label, _, _ in st.branches]
            for bi, (_, body, _) in enumerate(st.branches):
                choice_keys(body, key + (bi,), labels)
    return labels


def flatten(view, assign):
    """The actions one role takes when each choice takes the label `assign[key]`: the label messages and the branch's actions."""
    out = []
    for a in view:
        if a[0] in ("send", "recv"):
            out.append(a)
        elif a[0] == "select":
            for peer in a[1]:
                out.append(("send", peer, LABEL))
            out.extend(flatten(dict(a[2])[assign[a[3]]], assign))
        elif a[0] == "offer":
            out.append(("recv", a[1], LABEL))
            out.extend(flatten(dict(a[2])[assign[a[3]]], assign))
    return out


def simulate(actions, roles):
    """Runs the roles' flattened actions, with one message in flight on each directed wire. Returns a problem as text,
    or None when every role finishes and no message is left unread."""
    pc = {r: 0 for r in roles}
    wire = {(a, b): [] for a in roles for b in roles if a != b}
    while True:
        progressed = False
        for r in roles:
            acts = actions[r]
            while pc[r] < len(acts):
                kind, peer, ty = acts[pc[r]]
                if kind == "send":
                    if wire[(r, peer)]:
                        break                       # the wire is full: wait for the receiver
                    wire[(r, peer)].append(ty)
                else:
                    if not wire[(peer, r)]:
                        break                       # nothing has arrived yet
                    got = wire[(peer, r)].pop(0)
                    if got != ty:
                        return f"{r} expects {ty} from {peer}, but {peer} sent {got}"
                pc[r] += 1
                progressed = True
        if all(pc[r] == len(actions[r]) for r in roles):
            break
        if not progressed:
            waiting = ", ".join(f"{r} waits for {actions[r][pc[r]][1]}" for r in roles if pc[r] < len(actions[r]))
            return f"the roles wait on each other: {waiting}"
    left = [f"{a} to {b}" for (a, b), q in wire.items() if q]
    if left:
        return "a message is sent but never received: " + ", ".join(left)
    return None


def problems(views_by_role, roles):
    """Every problem of a projection, over every choice the protocol can take. `views_by_role` is {role: view}, and the
    choice keys are read from the views. Returns a list of texts; it is empty for a sound projection."""
    keys = {}
    for view in views_by_role.values():
        _collect(view, keys)
    names = sorted(keys)
    out = []
    for combo in _product([keys[k] for k in names]):
        assign = dict(zip(names, combo))
        actions = {r: flatten(views_by_role[r], assign) for r in roles}
        msg = simulate(actions, roles)
        if msg is not None:
            where = ", ".join(f"choice {k} takes {assign[k]}" for k in names) or "no choices"
            out.append(f"{msg} ({where})")
            if len(out) >= 3:
                break
    return out


def _collect(view, keys):
    for a in view:
        if a[0] == "select" or a[0] == "offer":
            keys[a[3]] = [label for label, _ in a[2]]
            for _, body in a[2]:
                _collect(body, keys)


def _product(lists):
    if not lists:
        yield ()
        return
    for x in lists[0]:
        for rest in _product(lists[1:]):
            yield (x,) + rest
