"""Projection of a three-party protocol to each role's local view (see the spec, section 18b).

A local view is a list of actions, in the order the role takes them:
  ("send", peer, type)              this role sends a value of `type` to `peer`
  ("recv", peer, type)              this role receives a value of `type` from `peer`
  ("select", peers, branches)       this role decides: it first sends each branch's label to each of `peers`, then the
                                    branch's actions. `branches` is [(label, actions)].
  ("offer", chooser, branches)      another role decides: this role first receives the label from `chooser`, then the
                                    actions of that branch. `branches` is [(label, actions)].
A branch that does not involve this role has no actions for it, but a role that is not the chooser still follows the
branch label, so every role sees every choice.
"""
from .ast import ProtoMsg, ProtoChoice


def project(steps, role, roles):
    """The local view of `role` for the list of protocol `steps`; `roles` is the protocol's three roles."""
    out = []
    for st in steps:
        if st.__class__ is ProtoMsg:
            if st.sender == role:
                out.append(("send", st.receiver, st.type))
            elif st.receiver == role:
                out.append(("recv", st.sender, st.type))
        elif st.__class__ is ProtoChoice:
            branches = [(label, project(body, role, roles)) for label, body, _ in st.branches]
            if st.chooser == role:
                peers = [r for r in roles if r != role]
                out.append(("select", peers, branches))
            else:
                out.append(("offer", st.chooser, branches))
    return out


def views(pd):
    """{role: local view} for every role of protocol declaration `pd`."""
    return {r: project(pd.steps, r, pd.roles) for r in pd.roles}
