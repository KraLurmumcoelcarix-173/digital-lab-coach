"""
Subcircuit-instance pin placement must match Digital's GenericShape.
"""

from dlc.parser.dig_parser import parse_dig_file
from dlc.parser.netlist import _subcircuit_pin_specs, build_netlist
from dlc.analyzer import check_all_l1


def _in(label, x, y):
    return (
        '<visualElement><elementName>In</elementName>'
        '<elementAttributes><entry><string>Label</string>'
        f'<string>{label}</string></entry></elementAttributes>'
        f'<pos x="{x}" y="{y}"/></visualElement>'
    )


def _clock(label, x, y):
    return (
        '<visualElement><elementName>Clock</elementName>'
        '<elementAttributes><entry><string>Label</string>'
        f'<string>{label}</string></entry></elementAttributes>'
        f'<pos x="{x}" y="{y}"/></visualElement>'
    )


def _out(label, x, y):
    return (
        '<visualElement><elementName>Out</elementName>'
        '<elementAttributes><entry><string>Label</string>'
        f'<string>{label}</string></entry></elementAttributes>'
        f'<pos x="{x}" y="{y}"/></visualElement>'
    )


def _circuit(elements, width=None):
    attrs = (
        '<attributes><entry><string>Width</string>'
        f'<int>{width}</int></entry></attributes>'
    ) if width is not None else '<attributes/>'
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<circuit><version>2</version>{attrs}'
        f'<visualElements>{"".join(elements)}</visualElements>'
        '<wires/></circuit>'
    )


def _child_specs(tmp_path, n_in, n_out, width=None, clock_last=False):
    elements = []
    for i in range(n_in - (1 if clock_last else 0)):
        elements.append(_in(f"I{i}", 0, i * 60))
    if clock_last:
        elements.append(_clock("CK", 0, (n_in - 1) * 60))
    for i in range(n_out):
        elements.append(_out(f"O{i}", 400, i * 60))
    path = tmp_path / "child.dig"
    path.write_text(_circuit(elements, width=width))
    child = parse_dig_file(str(path))
    specs = _subcircuit_pin_specs(child)
    ins = [(s.name, s.offset_x, s.offset_y) for s in specs if s.direction == "in"]
    outs = [(s.name, s.offset_x, s.offset_y) for s in specs if s.direction == "out"]
    return ins, outs


def test_single_output_two_inputs_skips_centre(tmp_path):
    ins, outs = _child_specs(tmp_path, 2, 1)
    assert [(x, y) for _, x, y in ins] == [(0, 0), (0, 40)]
    assert [(x, y) for _, x, y in outs] == [(60, 20)]


def test_single_output_three_inputs_centres_output(tmp_path):
    ins, outs = _child_specs(tmp_path, 3, 1)
    assert [(x, y) for _, x, y in ins] == [(0, 0), (0, 20), (0, 40)]
    assert [(x, y) for _, x, y in outs] == [(60, 20)]


def test_single_output_four_inputs_skips_centre(tmp_path):
    ins, outs = _child_specs(tmp_path, 4, 1)
    assert [(x, y) for _, x, y in ins] == [(0, 0), (0, 20), (0, 60), (0, 80)]
    assert [(x, y) for _, x, y in outs] == [(60, 40)]


def test_single_output_five_inputs_centres_output(tmp_path):
    ins, outs = _child_specs(tmp_path, 5, 1)
    assert [(x, y) for _, x, y in ins] == [
        (0, 0), (0, 20), (0, 40), (0, 60), (0, 80)]
    assert [(x, y) for _, x, y in outs] == [(60, 40)]


def test_single_output_single_input_plain(tmp_path):
    ins, outs = _child_specs(tmp_path, 1, 1)
    assert [(x, y) for _, x, y in ins] == [(0, 0)]
    assert [(x, y) for _, x, y in outs] == [(60, 0)]


def test_multi_output_stacks_plainly(tmp_path):
    ins, outs = _child_specs(tmp_path, 3, 2)
    assert [(x, y) for _, x, y in ins] == [(0, 0), (0, 20), (0, 40)]
    assert [(x, y) for _, x, y in outs] == [(60, 0), (60, 20)]


def test_multi_output_even_inputs_no_skip(tmp_path):
    ins, outs = _child_specs(tmp_path, 4, 3)
    assert [(x, y) for _, x, y in ins] == [(0, 0), (0, 20), (0, 40), (0, 60)]
    assert [(x, y) for _, x, y in outs] == [(60, 0), (60, 20), (60, 40)]


def test_width_attribute_moves_output_column(tmp_path):
    ins, outs = _child_specs(tmp_path, 5, 1, width=8)
    assert [(x, y) for _, x, y in outs] == [(160, 40)]


def test_clock_counts_as_input_slot(tmp_path):
    ins, outs = _child_specs(tmp_path, 5, 1, clock_last=True)
    assert [n for n, _, _ in ins] == ["I0", "I1", "I2", "I3", "CK"]
    assert [(x, y) for _, x, y in ins] == [
        (0, 0), (0, 20), (0, 40), (0, 60), (0, 80)]
    assert [(x, y) for _, x, y in outs] == [(60, 40)]


def _wire(x1, y1, x2, y2):
    return f'<wire><p1 x="{x1}" y="{y1}"/><p2 x="{x2}" y="{y2}"/></wire>'


def test_five_in_one_out_instance_binds_at_real_positions(tmp_path):
    # Parent wires the instance at Digital's REAL pin spots: inputs at
    # y+0..y+80 and the single output at (x+60, y+40). Before the
    # GenericShape fix DLC looked for that output at (x+60, y+0), missed
    # it, and reported the downstream input as undriven.
    elements = [_in(f"I{i}", 0, i * 60) for i in range(5)]
    elements.append(_out("Y", 400, 0))
    (tmp_path / "five.dig").write_text(_circuit(elements))

    parent_elems = [_in(f"P{i}", -100, i * 20) for i in range(5)]
    parent_elems.append(
        '<visualElement><elementName>five.dig</elementName>'
        '<elementAttributes/><pos x="0" y="0"/></visualElement>'
    )
    parent_elems.append(_out("R", 160, 40))
    wires = [_wire(-80, i * 20, 0, i * 20) for i in range(5)]
    wires.append(_wire(60, 40, 160, 40))
    parent = tmp_path / "parent.dig"
    parent.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<circuit><version>2</version><attributes/>'
        f'<visualElements>{"".join(parent_elems)}</visualElements>'
        f'<wires>{"".join(wires)}</wires></circuit>'
    )
    circ = parse_dig_file(str(parent))
    issues = check_all_l1(circ)
    assert not [b for b in issues.issues if b.kind == "dangling_input"], \
        [b.title for b in issues.issues]
    netlist = build_netlist(circ)
    inst_idx = next(
        i for i, c in enumerate(circ.components)
        if c.element_name == "five.dig")
    bound = {
        (p.component_index, p.pin_name)
        for net in netlist.nets for p in net.pins
    }
    for pin in ("I0", "I1", "I2", "I3", "I4", "Y"):
        assert (inst_idx, pin) in bound


def test_two_in_one_out_instance_binds_at_real_positions(tmp_path):
    elements = [_in("A", 0, 0), _in("B", 0, 80), _out("Y", 400, 0)]
    (tmp_path / "two.dig").write_text(_circuit(elements))

    parent_elems = [
        _in("PA", -100, 0), _in("PB", -100, 40),
        '<visualElement><elementName>two.dig</elementName>'
        '<elementAttributes/><pos x="0" y="0"/></visualElement>',
        _out("R", 160, 20),
    ]
    wires = [
        _wire(-80, 0, 0, 0), _wire(-80, 40, 0, 40),
        _wire(60, 20, 160, 20),
    ]
    parent = tmp_path / "parent.dig"
    parent.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<circuit><version>2</version><attributes/>'
        f'<visualElements>{"".join(parent_elems)}</visualElements>'
        f'<wires>{"".join(wires)}</wires></circuit>'
    )
    circ = parse_dig_file(str(parent))
    issues = check_all_l1(circ)
    assert not [b for b in issues.issues if b.kind == "dangling_input"], \
        [b.title for b in issues.issues]


# A child whose circuit settings choose the "Custom" shape names the
# position of every pin itself.

_CUSTOM_PINS = {"A_i": (20, 0), "B_i": (60, 0), "C_in": (0, 40),
                "S": (40, 80), "C_out": (80, 40)}


def _custom_child_xml(pins=_CUSTOM_PINS, shape_type="CUSTOM", with_shape=True):
    entries = "".join(
        f'<entry><string>{name}</string><pin><pos x="{x}" y="{y}"/>'
        '<showLabel>false</showLabel></pin></entry>'
        for name, (x, y) in pins.items())
    shape = ('<entry><string>customShape</string><shape><pins>'
             f'{entries}</pins></shape></entry>') if with_shape else ''
    attrs = ('<attributes><entry><string>shapeType</string>'
             f'<shapeType>{shape_type}</shapeType></entry>{shape}</attributes>')
    elements = [_in("A_i", 0, 0), _in("B_i", 0, 60), _in("C_in", 0, 120),
                _out("S", 400, 0), _out("C_out", 400, 60)]
    return ('<?xml version="1.0" encoding="utf-8"?>'
            f'<circuit><version>2</version>{attrs}'
            f'<visualElements>{"".join(elements)}</visualElements>'
            '<wires/></circuit>')


def _placed(specs):
    return {s.name: (s.offset_x, s.offset_y, s.direction) for s in specs}


def test_custom_shape_puts_each_pin_where_the_child_says(tmp_path):
    path = tmp_path / "adder.dig"
    path.write_text(_custom_child_xml())
    got = _placed(_subcircuit_pin_specs(parse_dig_file(str(path))))
    assert got == {
        "A_i": (20, 0, "in"), "B_i": (60, 0, "in"), "C_in": (0, 40, "in"),
        "S": (40, 80, "out"), "C_out": (80, 40, "out"),
    }


def test_custom_shape_type_without_a_drawn_shape_uses_the_plain_box(tmp_path):
    custom, plain = tmp_path / "custom.dig", tmp_path / "plain.dig"
    custom.write_text(_custom_child_xml(with_shape=False))
    plain.write_text(_custom_child_xml(shape_type="DEFAULT", with_shape=False))
    assert (_placed(_subcircuit_pin_specs(parse_dig_file(str(custom))))
            == _placed(_subcircuit_pin_specs(parse_dig_file(str(plain)))))


def test_the_plain_box_ignores_a_drawn_shape_the_child_does_not_use(tmp_path):
    drawn, plain = tmp_path / "drawn.dig", tmp_path / "plain.dig"
    drawn.write_text(_custom_child_xml(shape_type="DEFAULT"))
    plain.write_text(_custom_child_xml(shape_type="DEFAULT", with_shape=False))
    assert (_placed(_subcircuit_pin_specs(parse_dig_file(str(drawn))))
            == _placed(_subcircuit_pin_specs(parse_dig_file(str(plain)))))


def test_custom_shape_instance_is_wired_at_the_named_positions(tmp_path):
    (tmp_path / "adder.dig").write_text(_custom_child_xml())
    parent_elems = [
        _in("a", 320, 260), _in("b", 360, 260), _in("c", 260, 340),
        '<visualElement><elementName>adder.dig</elementName>'
        '<elementAttributes/><pos x="300" y="300"/></visualElement>',
        _out("s", 340, 420), _out("co", 420, 340),
    ]
    wires = [
        _wire(320, 260, 320, 300), _wire(360, 260, 360, 300),
        _wire(260, 340, 300, 340), _wire(340, 380, 340, 420),
        _wire(380, 340, 420, 340),
    ]
    parent = tmp_path / "parent.dig"
    parent.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<circuit><version>2</version><attributes/>'
        f'<visualElements>{"".join(parent_elems)}</visualElements>'
        f'<wires>{"".join(wires)}</wires></circuit>'
    )
    circ = parse_dig_file(str(parent))
    issues = check_all_l1(circ)
    assert [b.title for b in issues.issues] == []
    netlist = build_netlist(circ)
    inst_idx = next(
        i for i, c in enumerate(circ.components)
        if c.element_name == "adder.dig")
    where = {
        p.pin_name: (p.x, p.y)
        for net in netlist.nets for p in net.pins
        if p.component_index == inst_idx
    }
    assert where == {"A_i": (320, 300), "B_i": (360, 300), "C_in": (300, 340),
                     "S": (340, 380), "C_out": (380, 340)}
