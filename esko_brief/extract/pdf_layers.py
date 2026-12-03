"""Optional content groups (layers): list them and attribute every span / drawing / image to an OCG *xref*.

Layer names are not unique (an Esko file can have five OCGs called "Dimensions and text"), and PyMuPDF only
reports a name on each item. Attribution therefore works by xref, using two independent methods:

1. walk_oc_sections(): pikepdf walks the page content stream and every Form XObject, following the
   `/OC <prop> BDC ... EMC` marked-content sections (and any XObject's own /OC key), and counts the painting,
   text and image operators inside each OCG xref.
2. attribute_items(): for each OCG xref that the walk found content for, PyMuPDF re-opens the document with
   only that OCG switched off. The items that disappear belong to that OCG. (MuPDF evaluates the same /OC
   marked-content properties when it skips hidden content.)

verify_attribution() then checks that both methods agree, per xref.
"""

from __future__ import annotations

import io
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import pikepdf
import pymupdf

from esko_brief.model.pack_model import OCGInfo, PackModel
from esko_brief.rules_loader import load_rules

PAINT_OPS = {"f", "F", "f*", "S", "s", "B", "B*", "b", "b*"}
TEXT_OPS = {"Tj", "TJ", "'", '"'}
MAX_FORM_DEPTH = 20


# ----------------------------------------------------------------------------------------------- listing


def list_ocgs(doc: pymupdf.Document, pdf: pikepdf.Pdf) -> list[dict]:
    """All OCGs with xref, name, default state and position in the viewer's layer list (/D /Order)."""
    in_order: dict[int, int | None] = {}  # xref -> ui parent xref

    def walk_order(arr, parent: int | None) -> None:
        last: int | None = parent
        for item in arr:
            if isinstance(item, pikepdf.Array):
                walk_order(item, last)
            elif isinstance(item, pikepdf.Dictionary) and item.objgen[0]:
                in_order[item.objgen[0]] = parent
                last = item.objgen[0]

    try:
        order = pdf.Root.OCProperties.D.get("/Order")
        if order is not None:
            walk_order(order, None)
    except (AttributeError, KeyError):
        pass

    out = []
    for xref, info in sorted(doc.get_ocgs().items()):
        out.append(
            {
                "xref": xref,
                "name": info.get("name") or "",
                "on": bool(info.get("on", True)),
                "in_ui_order": xref in in_order,
                "ui_parent_xref": in_order.get(xref),
            }
        )
    return out


# -------------------------------------------------------------------------------------------- pikepdf walk


@dataclass
class OCWalk:
    paint: Counter = field(default_factory=Counter)  # innermost xref (or None) -> painting operators
    text: Counter = field(default_factory=Counter)  # innermost xref -> text-showing operators
    images: Counter = field(default_factory=Counter)  # innermost xref -> image placements
    shadings: Counter = field(
        default_factory=Counter
    )  # innermost xref -> `sh` operators (not in get_drawings)
    chains: Counter = field(default_factory=Counter)  # (outer, ..., inner) -> operators seen with that chain
    names: dict[int, str] = field(default_factory=dict)  # xref -> /Name of every OCG referenced by content
    ocmd_groups: set = field(default_factory=set)  # member xref tuples of multi-member OCMDs
    unsupported: list[str] = field(default_factory=list)

    @property
    def referenced(self) -> set[int]:
        return {x for chain in self.chains for x in chain}


def _ocg_xrefs(obj, walk: OCWalk) -> list[int]:
    """OCG xrefs referenced by an /OC value (an OCG, or an OCMD expanded to its member OCGs)."""
    if obj is None or not isinstance(obj, pikepdf.Dictionary):
        return []
    if obj.get("/Type") == "/OCMD":
        members = obj.get("/OCGs")
        if members is None:
            walk.unsupported.append("OCMD without /OCGs (visibility expression) - members unknown")
            return []
        members = members if isinstance(members, pikepdf.Array) else [members]
        out = []
        for m in members:
            if isinstance(m, pikepdf.Dictionary) and m.objgen[0]:
                walk.names[m.objgen[0]] = str(m.get("/Name", ""))
                out.append(m.objgen[0])
        if len(out) > 1:
            walk.ocmd_groups.add(tuple(out))
        return out
    if not obj.objgen[0]:
        return []
    walk.names[obj.objgen[0]] = str(obj.get("/Name", ""))
    return [obj.objgen[0]]


def walk_oc_sections(pdf: pikepdf.Pdf, page_index: int = 0) -> OCWalk:
    walk = OCWalk()
    page = pdf.pages[page_index]

    def run(stream_owner, resources, outer: list[int], depth: int) -> None:
        if depth > MAX_FORM_DEPTH:
            walk.unsupported.append("Form XObject nesting deeper than limit")
            return
        props = resources.get("/Properties", {}) if resources is not None else {}
        xobjects = resources.get("/XObject", {}) if resources is not None else {}
        stack: list[list[int]] = []
        for instr in pikepdf.parse_content_stream(stream_owner):
            op = str(instr.operator)
            if op == "BDC":
                tag, prop = instr.operands
                if str(tag) == "/OC":
                    pdict = props.get(prop) if isinstance(prop, pikepdf.Name) else prop
                    stack.append(_ocg_xrefs(pdict, walk))
                else:
                    stack.append([])
                continue
            if op == "BMC":
                stack.append([])
                continue
            if op == "EMC":
                if stack:
                    stack.pop()
                continue
            chain = outer + [x for entry in stack for x in entry]
            inner = chain[-1] if chain else None
            if op in PAINT_OPS:
                walk.paint[inner] += 1
            elif op in TEXT_OPS:
                walk.text[inner] += 1
            elif op == "sh":
                walk.shadings[inner] += 1
            elif op == "INLINE IMAGE":
                walk.images[inner] += 1
            elif op == "Do":
                xobj = xobjects.get(instr.operands[0])
                if xobj is None:
                    continue
                own = _ocg_xrefs(xobj.get("/OC"), walk)
                full = chain + own
                if xobj.get("/Subtype") == "/Form":
                    run(xobj, xobj.get("/Resources", resources), full, depth + 1)
                    continue
                if xobj.get("/Subtype") == "/Image":
                    walk.images[full[-1] if full else None] += 1
                    if full:
                        walk.chains[tuple(full)] += 1
                continue
            else:
                continue
            if chain:
                walk.chains[tuple(chain)] += 1

    run(page.obj, page.obj.get("/Resources"), [], 0)
    return walk


# ---------------------------------------------------------------------------------- toggle attribution


def _r(values, nd: int = 1):
    return None if values is None else tuple(round(float(v), nd) for v in values)


def span_text(span: dict) -> str:
    return "".join(chr(c[0]) for c in span["chars"])


def span_key(s: dict) -> tuple:
    return ("span", s["type"], span_text(s), _r(s["bbox"]))


def drawing_key(d: dict) -> tuple:
    return ("draw", d["type"], _r(d["rect"]), len(d["items"]), _r(d.get("fill"), 3), _r(d.get("color"), 3))


def image_key(entry: tuple) -> tuple:
    return ("image", entry[0], _r(entry[1]))


@dataclass
class PageItems:
    spans: list[dict]
    drawings: list[dict]
    images: list[tuple[int, tuple]]  # (seqno, bboxlog entry)


def extract_items(page: pymupdf.Page) -> PageItems:
    bboxlog = page.get_bboxlog()
    images = [(i, e) for i, e in enumerate(bboxlog) if "image" in e[0]]
    return PageItems(spans=page.get_texttrace(), drawings=page.get_drawings(), images=images)


def declare_ocgs(raw: bytes, xrefs: list[int]) -> bytes:
    """Return a copy of the PDF where the given OCG objects are listed in /OCProperties/OCGs.

    Content can reference an OCG that the catalog never declares; MuPDF can only switch declared OCGs.
    PyMuPDF keeps object numbers, so xrefs stay valid in the copy.
    """
    if not xrefs:
        return raw
    doc = pymupdf.open("pdf", raw)
    cat = doc.pdf_catalog()
    refs = " ".join(f"{x} 0 R" for x in xrefs)
    kind, value = doc.xref_get_key(cat, "OCProperties/OCGs")
    if kind == "array":
        doc.xref_set_key(cat, "OCProperties/OCGs", value.rstrip()[:-1] + f" {refs}]")
    else:
        doc.xref_set_key(cat, "OCProperties", f"<</OCGs[{refs}]/D<</Order[{refs}]>>>>")
    return doc.tobytes()


def undeclared_ocgs(ocgs: list[dict], walk: OCWalk) -> list[dict]:
    declared = {o["xref"] for o in ocgs}
    return [
        {"xref": x, "name": walk.names.get(x, ""), "on": True, "in_ui_order": False, "ui_parent_xref": None}
        for x in sorted(walk.referenced - declared)
    ]


def open_with_ocg_states(raw: bytes, all_xrefs: list[int], off: list[int]) -> pymupdf.Document:
    """Re-open the PDF with every OCG on except `off`. Re-opening is required for MuPDF to apply the change."""
    doc = pymupdf.open("pdf", raw)
    if all_xrefs:
        on = [x for x in all_xrefs if x not in set(off)]
        doc.set_layer(-1, basestate="ON", on=on, off=list(off))
        doc = pymupdf.open("pdf", doc.tobytes())
    return doc


@dataclass
class Attribution:
    base_doc: pymupdf.Document
    items: PageItems
    span_chains: list[list[int]]
    drawing_chains: list[list[int]]
    image_chains: list[list[int]]
    ambiguous: list[str] = field(default_factory=list)
    removal_size: dict[int, int] = field(default_factory=dict)


def _all_keys(items: PageItems) -> list[tuple]:
    return (
        [span_key(s) for s in items.spans]
        + [drawing_key(d) for d in items.drawings]
        + [image_key(e) for _, e in items.images]
    )


def attribute_items(raw: bytes, walk: OCWalk, all_xrefs: list[int], page_index: int = 0) -> Attribution:
    base_doc = open_with_ocg_states(raw, all_xrefs, off=[])
    items = extract_items(base_doc[page_index])
    keys = _all_keys(items)
    base_count = Counter(keys)
    members: dict[int, set[int]] = defaultdict(set)  # item index -> xrefs that remove it
    removal_size: dict[int, int] = {}
    ambiguous: set[tuple] = set()

    positions: dict[tuple, list[int]] = defaultdict(list)
    for i, k in enumerate(keys):
        positions[k].append(i)

    def removed_by(off: list[int]) -> Counter:
        doc_x = open_with_ocg_states(raw, all_xrefs, off=off)
        return base_count - Counter(_all_keys(extract_items(doc_x[page_index])))

    for x in sorted(walk.referenced & set(all_xrefs)):
        removed = removed_by([x])
        removal_size[x] = sum(removed.values())
        for k, n in removed.items():
            idxs = positions[k]
            if n < len(idxs):
                ambiguous.add(k)
            for i in idxs[:n]:
                members[i].add(x)

    # An "AnyOn" OCMD hides its content only when all members are off: switch each member set off together.
    # Items that only disappear then belong to the whole group.
    for group in sorted(walk.ocmd_groups):
        if not set(group) <= set(all_xrefs):
            continue
        for k, n in removed_by(list(group)).items():
            for i in positions[k][:n]:
                if not members[i] & set(group):
                    members[i] |= set(group)

    def order(xs: set[int]) -> list[int]:
        for chain in walk.chains:
            if set(chain) == xs:
                return list(dict.fromkeys(chain))
        return sorted(xs, key=lambda x: (-removal_size.get(x, 0), x))

    chains = [order(members[i]) if members[i] else [] for i in range(len(keys))]
    ns, nd = len(items.spans), len(items.drawings)
    return Attribution(
        base_doc=base_doc,
        items=items,
        span_chains=chains[:ns],
        drawing_chains=chains[ns : ns + nd],
        image_chains=chains[ns + nd :],
        ambiguous=[repr(k[:3]) for k in sorted(ambiguous, key=repr)],
        removal_size=removal_size,
    )


# -------------------------------------------------------------------------------------------------- roles


@dataclass
class RoleResolver:
    rules: list[tuple[str, list[re.Pattern]]]
    default_role: str

    @classmethod
    def from_rules(cls, cfg: dict | None = None) -> RoleResolver:
        cfg = cfg or load_rules("layers.yaml")
        compiled = [(r["role"], [re.compile(p, re.I) for p in r["patterns"]]) for r in cfg["roles"]]
        return cls(rules=compiled, default_role=cfg.get("default_role", "artwork"))

    def match(self, name: str) -> str | None:
        for role, patterns in self.rules:
            if any(p.search(name.strip()) for p in patterns):
                return role
        return None


def resolve_ocg_roles(ocgs: list[dict], walk: OCWalk, resolver: RoleResolver) -> dict[int, tuple[str, str]]:
    """xref -> (role, source) where source is rule | ancestor | default."""
    names = {o["xref"]: o["name"] for o in ocgs}
    direct = {x: resolver.match(n) for x, n in names.items()}
    out: dict[int, tuple[str, str]] = {}
    for x in names:
        if direct[x]:
            out[x] = (direct[x], "rule")
            continue
        inherited = None
        for chain in walk.chains:
            if x in chain:
                for anc in reversed(chain[: chain.index(x)]):
                    if direct.get(anc):
                        inherited = direct[anc]
                        break
            if inherited:
                break
        out[x] = (inherited, "ancestor") if inherited else (resolver.default_role, "default")
    return out


def item_role(chain: list[int], roles: dict[int, tuple[str, str]]) -> str:
    """Innermost OCG decides; but content nested inside a non-artwork group is never artwork."""
    if not chain:
        return "artwork"
    role = roles.get(chain[-1], ("artwork", "default"))[0]
    if role == "artwork":
        for anc in chain[:-1]:
            anc_role, source = roles.get(anc, ("artwork", "default"))
            if anc_role != "artwork" and source == "rule":
                return anc_role
    return role


# ------------------------------------------------------------------------------------------- verification


def build_ocg_infos(
    ocgs: list[dict], roles: dict[int, tuple[str, str]], walk: OCWalk, attr: Attribution, model: PackModel
) -> list[OCGInfo]:
    """Per-OCG counts from both methods, and ATTRIBUTION_MISMATCH warnings where they disagree."""
    span_n = Counter(c[-1] for c in attr.span_chains if c)
    draw_n = Counter(c[-1] for c in attr.drawing_chains if c)
    img_n = Counter(c[-1] for c in attr.image_chains if c)
    nested_n = Counter(x for c in attr.span_chains + attr.drawing_chains + attr.image_chains for x in c[:-1])
    infos = []
    for o in ocgs:
        x = o["xref"]
        role, source = roles[x]
        info = OCGInfo(
            xref=x,
            name=o["name"],
            in_ui_order=o["in_ui_order"],
            ui_parent_xref=o["ui_parent_xref"],
            default_on=o["on"],
            role=role,
            role_source=source,
            walk_paint_ops=walk.paint.get(x, 0),
            walk_text_ops=walk.text.get(x, 0),
            walk_image_ops=walk.images.get(x, 0),
            drawings=draw_n.get(x, 0),
            spans=span_n.get(x, 0),
            images=img_n.get(x, 0),
            nested_items=nested_n.get(x, 0),
        )
        problems = []
        if info.drawings != info.walk_paint_ops:
            problems.append(f"drawings {info.drawings} vs paint ops {info.walk_paint_ops}")
        if info.images != info.walk_image_ops:
            problems.append(f"images {info.images} vs image ops {info.walk_image_ops}")
        if (info.spans > 0) != (info.walk_text_ops > 0):
            problems.append(f"spans {info.spans} vs text ops {info.walk_text_ops}")
        if problems:
            info.attribution_ok = False
            model.warn(
                "ATTRIBUTION_MISMATCH",
                f"OCG {x} '{o['name']}': walk and toggle disagree ({'; '.join(problems)})",
                [f"ocg:{x}"],
            )
        has_content = info.drawings or info.spans or info.images
        if source == "default" and has_content:
            model.warn(
                "UNKNOWN_LAYER_ROLE",
                f"OCG {x} '{o['name']}' matches no rule in rules/layers.yaml; treated as '{role}'",
                [f"ocg:{x}"],
            )
        if not o["on"] and has_content:
            model.warn(
                "LAYER_OFF_BY_DEFAULT",
                f"OCG {x} '{o['name']}' is off by default; its content is extracted but would not print/show",
                [f"ocg:{x}"],
            )
        infos.append(info)

    # Content outside any OCG must also agree
    unlayered_draw = sum(1 for c in attr.drawing_chains if not c)
    if ocgs and unlayered_draw != walk.paint.get(None, 0):
        model.warn(
            "ATTRIBUTION_MISMATCH",
            f"content outside OCGs: drawings {unlayered_draw} vs paint ops {walk.paint.get(None, 0)}",
        )
    for k in attr.ambiguous:
        model.warn(
            "AMBIGUOUS_ITEM_KEY", f"identical items with different layers, assigned by draw order: {k}"
        )
    for msg in walk.unsupported:
        model.warn("OC_UNSUPPORTED", msg)
    return infos


def open_pikepdf(raw: bytes) -> pikepdf.Pdf:
    return pikepdf.open(io.BytesIO(raw))
