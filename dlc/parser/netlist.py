"""
Net construction: turn a parsed Circuit's components + wires into nets.

A NET is a maximal set of points that are connected via:
  - wires whose endpoints share coordinates (transitively), and
  - tunnels that share a NetName.

A pin belongs to the net at exactly its own position, as in Digital: a
wire end, a tunnel or another pin at that position is connected to it,
and nothing else is. Pin positions come from pin_geometry.py, which holds
what Digital v0.31 itself reports.

    1. Union every wire's two endpoints.
    2. Union tunnel coordinates that share a NetName.
    3. Materialize nets from union-find groups.
    4. Put every pin on the net at its position; a pin with nothing there
       gets a net of its own and shows up as unconnected.
    5. Components with no known geometry (unresolved subcircuit files,
       unknown elements) get implicit pins from unclaimed wire ends within
       IMPLICIT_PIN_RADIUS, one pin per (component, net) pair.
"""

from dataclasses import dataclass, field

from dlc.parser.models import Circuit, Component, Wire
from dlc.parser.pin_geometry import _rotate, absolute_pin_positions


IMPLICIT_PIN_RADIUS = 500
_SUBCIRCUIT_DEFAULT_WIDTH_GRID = 3  # Digital's default custom-shape width:
# a child with no Width attribute renders 3 grid units (60 px) wide
# (verified against Digital's own SVG export of such instances).
NO_SIGNAL_ELEMENTS = {"Testcase", "Rectangle", "Text"}

SWITCH_CHANNEL_ELEMENTS = {"NFET", "PFET"}

class _UnionFind:
    """
    find(x): returns the canonical representative of x's group.
    union(a,b): merges the groups containing a and b.
    """

    def __init__(self):
        self._parent: dict = {}

    def _ensure(self, x):
        if x not in self._parent:
            self._parent[x] = x

    def find(self, x):
        self._ensure(x)
        root = x
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[x] != root:
            self._parent[x], x = root, self._parent[x]
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self._parent[ra] = rb

    def groups(self) -> dict:
        out: dict = {}
        for key in self._parent:
            root = self.find(key)
            out.setdefault(root, []).append(key)
        return out


@dataclass
class Pin:
    component_index: int
    element_name: str
    pin_name: str
    x: int
    y: int
    direction: str


@dataclass
class Net:
    """
    One electrical net.

    Fields:
      net_id:     stable integer id within a NetList.
      coords:     set of (x, y) coordinates that belong to this net.
      pins:       Pin objects attached to this net.
      tunnel_names: set of tunnel NetNames merged into this net (if any).
    """
    net_id: int
    coords: set = field(default_factory=set)
    pins: list = field(default_factory=list)
    tunnel_names: set = field(default_factory=set)

    def drivers(self) -> list:
        return [p for p in self.pins if p.direction == "out"]

    def sinks(self) -> list:
        return [p for p in self.pins if p.direction == "in"]

    def possible_drivers(self) -> list:
        return [
            p for p in self.pins
            if p.direction == "out"
            or p.direction == "weak"
            or (p.direction == "bidir"
                and p.element_name in SWITCH_CHANNEL_ELEMENTS)
        ]


@dataclass
class NetList:
    """
    All nets of a circuit, plus a coord -> net_id lookup.
    """
    nets: list = field(default_factory=list)
    by_coord: dict = field(default_factory=dict)

    def net_at(self, x: int, y: int):
        nid = self.by_coord.get((x, y))
        if nid is None:
            return None
        return self.nets[nid]

    def summary(self) -> str:
        n_with_driver = sum(1 for net in self.nets if net.possible_drivers())
        n_no_driver = sum(
            1 for net in self.nets if net.pins and not net.possible_drivers()
        )
        n_multi_driver = sum(1 for net in self.nets if len(net.drivers()) > 1)
        return (
            f"NetList: {len(self.nets)} nets, "
            f"{n_with_driver} driven, "
            f"{n_no_driver} undriven-with-pins, "
            f"{n_multi_driver} multi-driver"
        )
    
# Helpers

def _collect_wire_endpoints(circuit: Circuit) -> set[tuple[int, int]]:
    eps: set = set()
    for w in circuit.wires:
        eps.add(w.p1.as_tuple())
        eps.add(w.p2.as_tuple())
    return eps

def _subcircuit_shape(child, instance=None) -> str:
    # Digital: the box's own "Shape" setting wins unless it is DEFAULT, then
    # the child circuit's setting applies.
    shape = str((instance.attributes.get("shapeType") if instance is not None else None) or "DEFAULT")
    if shape == "DEFAULT":
        shape = str(child.attributes.get("shapeType") or "DEFAULT")
    return shape


def _layout_pin_specs(child) -> list:
    # Digital's "Layout" shape (LayoutShape): a pin sits on the side its
    # In/Out faces in the child, in the order the elements are drawn there.
    from dlc.parser.pin_geometry import PinSpec
    sides = {"left": [], "right": [], "top": [], "bottom": []}
    for i, c in enumerate(child.components):
        rot = _component_rotation(c) % 4
        if c.is_input() or c.element_name == "Clock":
            side, direction = ("left", "bottom", "right", "top")[rot], "in"
        elif c.is_output():
            side, direction = ("right", "top", "left", "bottom")[rot], "out"
        else:
            continue
        along = c.position.x if side in ("top", "bottom") else c.position.y
        sides[side].append((along, i, c, direction))
    height = max(len(sides["left"]), len(sides["right"])) + 1
    height = max(height, int(child.attributes.get("Height", 3)))
    width = max(len(sides["top"]), len(sides["bottom"])) + 1
    width = max(width, int(child.attributes.get("Width", _SUBCIRCUIT_DEFAULT_WIDTH_GRID)))
    pins = []
    for side, length in (("left", height), ("right", height), ("top", width), ("bottom", width)):
        row = sorted(sides[side], key=lambda t: t[0])
        n = len(row)
        delta = (length + 2) // (n + 1)
        start = (length - delta * (n - 1)) // 2
        for k, (_along, i, c, direction) in enumerate(row):
            at = (start + k * delta) * 20
            x, y = {"left": (0, at), "right": (width * 20, at),
                    "top": (at, 0), "bottom": (at, height * 20)}[side]
            pins.append(PinSpec(name=c.label or f"{direction}_{i}",
                                offset_x=x, offset_y=y, direction=direction))
    return pins


def _custom_pin_specs(child) -> list | None:
    # Digital's "Custom" shape (CustomShape): the child circuit names the
    # position of each pin itself. Without a drawn shape Digital falls back
    # to the plain box.
    from dlc.parser.pin_geometry import PinSpec
    shape = child.attributes.get("customShape")
    placed = shape.get("pins") if isinstance(shape, dict) else None
    if not placed:
        return None
    pins = []
    for i, c in enumerate(child.components):
        if c.is_input() or c.element_name == "Clock":
            direction = "in"
        elif c.is_output():
            direction = "out"
        else:
            continue
        at = placed.get(c.label) if c.label else None
        if at is None:
            continue
        pins.append(PinSpec(name=c.label, offset_x=int(at[0]),
                            offset_y=int(at[1]), direction=direction))
    return pins


def _subcircuit_pin_specs(child, instance=None) -> list:

    from dlc.parser.pin_geometry import PinSpec
    shape = _subcircuit_shape(child, instance)
    if shape == "LAYOUT":
        return _layout_pin_specs(child)
    if shape == "CUSTOM":
        custom = _custom_pin_specs(child)
        if custom is not None:
            return custom
    width_grid = int(child.attributes.get("Width", _SUBCIRCUIT_DEFAULT_WIDTH_GRID))
    body_width = width_grid * 20
    child_inputs = [
        c for c in child.components
        if c.is_input() or c.element_name == "Clock"
    ]
    child_outs = list(child.outputs())
    symmetric = len(child_outs) == 1
    n_in = len(child_inputs)
    out_offs = (n_in // 2) * 20 if symmetric else 0
    pins = []
    for i, child_in in enumerate(child_inputs):
        y = i * 20
        if symmetric and n_in % 2 == 0 and i >= n_in // 2:
            y += 20
        pins.append(PinSpec(
            name=child_in.label or f"in_{i}",
            offset_x=0,
            offset_y=y,
            direction="in",
        ))
    for i, child_out in enumerate(child_outs):
        pins.append(PinSpec(
            name=child_out.label or f"out_{i}",
            offset_x=body_width,
            offset_y=i * 20 + out_offs,
            direction="out",
        ))
    return pins

def _component_rotation(comp: Component) -> int:
    rotation = comp.attributes.get("rotation", 0)
    return rotation if isinstance(rotation, int) else 0


def _all_predicted_pins(circuit: Circuit) -> list:
    # Every RESOLVED child gets declared-pin predictions: pins follow the
    # child's In/Out file order, and the box width falls back to Digital's
    # real default (3 grid) when the child has no Width attribute. Only
    # unresolved children (missing files) are left to the implicit-pin path.
    sub_predicted = {}
    for sub_ref in circuit.subcircuits:
        if sub_ref.child_circuit is None:
            continue
        sub_predicted[id(sub_ref.parent_component)] = sub_ref.child_circuit
    out = []
    for c_idx, comp in enumerate(circuit.components):
        if comp.element_name.endswith(".dig") and id(comp) in sub_predicted:
            child = sub_predicted[id(comp)]
            rotation = _component_rotation(comp)
            for spec in _subcircuit_pin_specs(child, comp):
                dx, dy = _rotate(spec.offset_x, spec.offset_y, rotation)
                out.append((
                    c_idx,
                    (comp.position.x + dx, comp.position.y + dy),
                    spec,
                ))
        else:
            for abs_pos, spec in absolute_pin_positions(comp):
                out.append((c_idx, (abs_pos.x, abs_pos.y), spec))
    return out


def _make_pin(
    component_index: int,
    component: Component,
    spec,
    coord: tuple[int, int],
) -> Pin:
    return Pin(
        component_index=component_index,
        element_name=component.element_name,
        pin_name=spec.name,
        x=coord[0],
        y=coord[1],
        direction=spec.direction,
    )


def _attach_pin(
    netlist: NetList,
    pin: Pin,
    coord: tuple[int, int],
) -> None:
    nid = netlist.by_coord.get(coord)
    if nid is not None:
        netlist.nets[nid].pins.append(pin)
        return
    new_id = len(netlist.nets)
    new_net = Net(net_id=new_id, coords={coord}, pins=[pin])
    netlist.nets.append(new_net)
    netlist.by_coord[coord] = new_id


def _attach_pins_at_their_positions(circuit: Circuit, netlist: NetList) -> set:
    """
    Put every pin on the net at exactly its own position, as Digital does.
    A wire end, a tunnel or another pin at that position is connected to
    it. Anything else is not, however close: a wire that stops one grid
    step short of a pin leaves the pin open. A pin with nothing at its
    position gets a net of its own. Returns the positions that hold a pin.
    """
    taken: set = set()
    for c_idx, coord, spec in _all_predicted_pins(circuit):
        comp = circuit.components[c_idx]
        _attach_pin(netlist, _make_pin(c_idx, comp, spec, coord), coord)
        taken.add(coord)
    return taken


def _wire_endpoint_degree(circuit: Circuit) -> dict:
    """
    Return a dict {(x, y): N} where N is the number of wire endpoints
    landing on that coord. Degree 1 = exactly one wire terminates here. 
    Degree >= 2 = a wire L-bend or branching junction.
    """
    deg: dict = {}
    for w in circuit.wires:
        for ep in (w.p1.as_tuple(), w.p2.as_tuple()):
            deg[ep] = deg.get(ep, 0) + 1
    return deg


def _attach_implicit_pins(
    circuit: Circuit,
    netlist: NetList,
    endpoints: set,
    claimed_endpoints: set,
) -> None:
    
    """
    For components with no predicted geometry (subcircuit references and
    unknown element types), claim still-unattached wire endpoints as
    implicit pins. Each endpoint is assigned to the nearest such component
    within IMPLICIT_PIN_RADIUS, then deduped so each (component, net) pair
    gets at most one implicit pin.

    Critical filter: only degree-1 wire endpoints are eligible. A pin
    location is where exactly one wire terminates; degree-2 (L-bend) and
    degree-3+ (junction) coords are routing, not pins. 

    Only degree-1 wire endpoints are eligible.
    """
    sub_with_predicted = set()
    for sub_ref in circuit.subcircuits:
        if sub_ref.child_circuit is None:
            continue
        for idx, comp in enumerate(circuit.components):
            if comp is sub_ref.parent_component:
                sub_with_predicted.add(idx)
                break

    candidates = [
        (idx, comp) for idx, comp in enumerate(circuit.components)
        if not absolute_pin_positions(comp)
        and comp.element_name not in NO_SIGNAL_ELEMENTS
        and idx not in sub_with_predicted
    ]
    if not candidates:
        return

    deg = _wire_endpoint_degree(circuit)

    group_best: dict = {}
    for ep in endpoints:
        if ep in claimed_endpoints:
            continue
        if deg.get(ep, 0) != 1:
            continue
        best_idx = None
        best_dist = IMPLICIT_PIN_RADIUS + 1
        for idx, comp in candidates:
            d = abs(comp.position.x - ep[0]) + abs(comp.position.y - ep[1])
            if d < best_dist:
                best_dist = d
                best_idx = idx
            elif d == best_dist and best_idx is not None and idx < best_idx:
                best_idx = idx
        if best_idx is None:
            continue
        nid = netlist.by_coord.get(ep)
        if nid is None:
            continue
        key = (best_idx, nid)
        prev = group_best.get(key)
        if prev is None:
            group_best[key] = (best_dist, ep)
        else:
            prev_dist, prev_ep = prev
            if best_dist < prev_dist or (
                best_dist == prev_dist and ep < prev_ep
            ):
                group_best[key] = (best_dist, ep)

    for (c_idx, nid), (_dist, ep) in group_best.items():
        comp = circuit.components[c_idx]
        netlist.nets[nid].pins.append(
            Pin(
                component_index=c_idx,
                element_name=comp.element_name,
                pin_name=f"wire@{ep[0]},{ep[1]}",
                x=ep[0],
                y=ep[1],
                direction="unknown",
            )
        )
    _cap_subcircuit_implicit_pins(circuit, netlist)

def _cap_subcircuit_implicit_pins(circuit: Circuit, netlist: NetList) -> None:
    for sub_ref in circuit.subcircuits:
        child = sub_ref.child_circuit
        if child is None:
            continue
        inst_idx = None
        for idx, comp in enumerate(circuit.components):
            if comp is sub_ref.parent_component:
                inst_idx = idx
                break
        if inst_idx is None:
            continue

        n_clock_children = sum(
            1 for c in child.components if c.element_name == "Clock"
        )
        cap = len(child.inputs()) + len(child.outputs()) + n_clock_children
        anchor = circuit.components[inst_idx].position
        pins_with_net: list = []
        for net in netlist.nets:
            for pin in net.pins:
                if pin.component_index == inst_idx and pin.direction == "unknown":
                    d = abs(pin.x - anchor.x) + abs(pin.y - anchor.y)
                    pins_with_net.append((d, pin, net))

        if len(pins_with_net) <= cap:
            continue
        pins_with_net.sort(key=lambda t: (t[0], t[1].x, t[1].y))
        for _, pin, net in pins_with_net[cap:]:
            net.pins.remove(pin)

def _resolve_subcircuit_directions(
    circuit: Circuit, netlist: NetList
) -> None:
    """
    Assign direction and Label-based name to each subcircuit
    instance's implicit pins, using the child Circuit's In/Out elements as
    the port spec.

    Limitation: Works for the common Digital rendering convention 
    (Ins on the left edge, Outs on the right). 
    Edge cases (a child with bidirectional ports, or a layout
    Digital somehow renders differently) fall through unresolved and
    surface as warnings.
    """
    for sub_ref in circuit.subcircuits:
        child = sub_ref.child_circuit
        if child is None:
            continue

        inst_idx = None
        for idx, comp in enumerate(circuit.components):
            if comp is sub_ref.parent_component:
                inst_idx = idx
                break
        if inst_idx is None:
            continue

        implicit_pins = [
            pin for net in netlist.nets for pin in net.pins
            if pin.component_index == inst_idx and pin.direction == "unknown"
        ]
        if not implicit_pins:
            continue

        xs = [p.x for p in implicit_pins]
        if len(set(xs)) >= 2:
            midpoint = (min(xs) + max(xs)) / 2
            left = [p for p in implicit_pins if p.x < midpoint]
            right = [p for p in implicit_pins if p.x > midpoint]
        else:
            n_ins = len(child.inputs())
            implicit_sorted = sorted(implicit_pins, key=lambda p: p.y)
            left = implicit_sorted[:n_ins]
            right = implicit_sorted[n_ins:]

        left.sort(key=lambda p: p.y)
        right.sort(key=lambda p: p.y)

        child_ins = sorted(child.inputs(), key=lambda c: c.position.y)
        child_outs = sorted(child.outputs(), key=lambda c: c.position.y)

        for pin, child_in in zip(left, child_ins):
            pin.direction = "in"
            if child_in.label:
                pin.pin_name = child_in.label

        for pin, child_out in zip(right, child_outs):
            pin.direction = "out"
            if child_out.label:
                pin.pin_name = child_out.label


# Public API

def build_netlist(circuit: Circuit) -> NetList:
    """
    Build the NetList for a circuit.
    """
    uf = _UnionFind()

    # Step 1: unify wire-endpoint coords transitively.
    for wire in circuit.wires:
        a = wire.p1.as_tuple()
        b = wire.p2.as_tuple()
        uf.union(a, b)

    # Step 2: unify tunnel coords that share a NetName.
    tunnels_by_name: dict[str, list[tuple[int, int]]] = {}
    for comp in circuit.components:
        if comp.element_name != "Tunnel":
            continue
        net_name = comp.attributes.get("NetName")
        coord = comp.position.as_tuple()
        uf._ensure(coord)
        if net_name is not None:
            tunnels_by_name.setdefault(net_name, []).append(coord)

    for net_name, coords in tunnels_by_name.items():
        first = coords[0]
        for other in coords[1:]:
            uf.union(first, other)

    # Step 3: materialize nets from union-find groups.
    groups = uf.groups()
    netlist = NetList()
    for rep, members in groups.items():
        net_id = len(netlist.nets)
        net = Net(net_id=net_id, coords=set(members))
        for comp in circuit.components:
            if comp.element_name == "Tunnel":
                if comp.position.as_tuple() in net.coords:
                    nm = comp.attributes.get("NetName")
                    if nm is not None:
                        net.tunnel_names.add(nm)
        netlist.nets.append(net)
        for m in members:
            netlist.by_coord[m] = net_id

    # Step 4: every pin joins the net at exactly its own position.
    endpoints = _collect_wire_endpoints(circuit)
    claimed = _attach_pins_at_their_positions(circuit, netlist)

    # Step 5: implicit pins for no-geometry components, deduped per net.
    _attach_implicit_pins(circuit, netlist, endpoints, claimed)

    # Step 6: resolve subcircuit-instance pin directions
    # against the child circuit's In/Out elements.
    _resolve_subcircuit_directions(circuit, netlist)

    return netlist