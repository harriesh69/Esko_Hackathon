"""The 3D fold tree from dieline panels: a tube around the display panel, flaps on shared edges."""

from esko_brief.model.pack_model import Panel
from esko_brief.preview.carton import carton_tree, face_of


def panel(pid, name, role, box, pdp=False):
    x0, y0, x1, y1 = box
    return Panel(id=pid, name=name, role=role, is_pdp=pdp, polygon=[(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
                 bbox=box, area=(x1 - x0) * (y1 - y0))  # fmt: skip


def sheet():
    return [
        panel("g", "Glue flap", "glue", (0, 400, 45, 850)),
        panel("b", "Back", "main", (45, 400, 440, 850)),
        panel("r", "Side A", "main", (440, 400, 670, 850)),
        panel("f", "Front", "main", (670, 400, 1065, 850), pdp=True),
        panel("l", "Side B", "main", (1065, 400, 1290, 850)),
        panel("ft", "Top above Front", "top", (670, 170, 1065, 400)),
        panel("ft1", "Top above Front (fold 1)", "top", (670, 170, 860, 400)),
        panel("bt", "Top above Back", "top", (45, 170, 440, 400)),
        panel("rt", "Top above Side A", "top", (440, 170, 670, 400)),
        panel("tk", "Tuck", "tuck", (672, 0, 1063, 170)),
        panel("fb", "Bottom below Front", "bottom", (670, 850, 1065, 1080)),
    ]


def test_tube_and_flaps():
    tree = carton_tree(sheet())
    assert tree["ok"]
    nodes = {n["id"]: n for n in tree["nodes"]}
    assert nodes["f"]["parent"] is None
    assert (nodes["l"]["parent"], nodes["l"]["side"]) == ("f", "right")
    assert (nodes["r"]["parent"], nodes["r"]["side"]) == ("f", "left")
    assert (nodes["b"]["parent"], nodes["b"]["side"]) == ("r", "left")
    assert (nodes["ft"]["parent"], nodes["ft"]["side"], nodes["ft"]["layer"]) == ("f", "top", 2)
    assert (nodes["bt"]["layer"], nodes["rt"]["layer"]) == (
        1,
        0,
    )  # back lid under the front lid, side flap first
    assert nodes["tk"]["parent"] == "ft" and nodes["fb"]["side"] == "bottom"
    assert "g" not in nodes and "ft1" not in nodes  # glue flap and sub-folds are left out
    order = [n["id"] for n in tree["nodes"]]
    assert all(order.index(n["parent"]) < order.index(n["id"]) for n in tree["nodes"] if n["parent"])


def test_face_of_uses_panel_centre_with_y_up():
    tree = carton_tree(sheet())
    hit = face_of(tree["nodes"], [700, 420, 720, 440])  # near the front panel's top-left
    assert hit["panel"] == "f" and hit["x"] < 0 and hit["y"] > 0


def test_no_display_panel_means_no_3d():
    flat = [panel("w", "Whole page", "whole_page", (0, 0, 500, 500))]
    tree = carton_tree(flat)
    assert not tree["ok"] and tree["why"]
