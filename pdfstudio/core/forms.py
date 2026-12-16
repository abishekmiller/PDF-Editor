"""AcroForm fields: list, fill, create, flatten, and exchange data as XFDF or JSON."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import pymupdf as fitz

TYPE_NAMES = {
    fitz.PDF_WIDGET_TYPE_TEXT: "Text", fitz.PDF_WIDGET_TYPE_CHECKBOX: "Check box",
    fitz.PDF_WIDGET_TYPE_RADIOBUTTON: "Radio button", fitz.PDF_WIDGET_TYPE_COMBOBOX: "Drop-down",
    fitz.PDF_WIDGET_TYPE_LISTBOX: "List box", fitz.PDF_WIDGET_TYPE_SIGNATURE: "Signature",
    fitz.PDF_WIDGET_TYPE_BUTTON: "Button",
}
CREATE_TYPES = {"Text": fitz.PDF_WIDGET_TYPE_TEXT, "Check box": fitz.PDF_WIDGET_TYPE_CHECKBOX,
                "Drop-down": fitz.PDF_WIDGET_TYPE_COMBOBOX, "List box": fitz.PDF_WIDGET_TYPE_LISTBOX,
                "Radio button": fitz.PDF_WIDGET_TYPE_RADIOBUTTON, "Signature": fitz.PDF_WIDGET_TYPE_SIGNATURE}


@dataclass
class Field:
    page: int
    xref: int
    name: str
    kind: int
    value: object
    choices: list
    on_state: str = "Yes"
    readonly: bool = False

    @property
    def kind_name(self) -> str:
        return TYPE_NAMES.get(self.kind, "Other")


def list_fields(doc: fitz.Document) -> list[Field]:
    out = []
    for page in doc:
        for w in page.widgets() or []:
            on = "Yes"
            if w.field_type in (fitz.PDF_WIDGET_TYPE_CHECKBOX, fitz.PDF_WIDGET_TYPE_RADIOBUTTON):
                try:
                    on = w.on_state() or "Yes"
                except Exception:
                    pass
            out.append(Field(page.number, w.xref, w.field_name or f"field{w.xref}", w.field_type, w.field_value,
                             list(w.choice_values or []), on, bool(w.field_flags & 1)))
    return out


def _widget(doc: fitz.Document, page: int, xref: int):
    """Return (page, widget); the page object must stay referenced while the widget is used."""
    pg = doc[page]
    for w in pg.widgets() or []:
        if w.xref == xref:
            return pg, w
    return pg, None


def set_value(doc: fitz.Document, page: int, xref: int, value) -> None:
    pg, w = _widget(doc, page, xref)
    if w is None:
        raise KeyError(xref)
    if w.field_type == fitz.PDF_WIDGET_TYPE_CHECKBOX:
        w.field_value = w.on_state() if value in (True, "Yes", "On", 1, "1", "true") or value == w.on_state() else "Off"
    elif w.field_type == fitz.PDF_WIDGET_TYPE_RADIOBUTTON:
        w.field_value = value in (True, w.on_state())
    elif value in (None, "") and w.field_type == fitz.PDF_WIDGET_TYPE_TEXT:
        # PyMuPDF skips empty strings: draw a blank appearance, then clear the stored value.
        w.field_value = " "
        w.update()
        t, parent = doc.xref_get_key(xref, "Parent")
        target = int(parent.split()[0]) if t == "xref" else xref
        doc.xref_set_key(target, "V", "()")
        return
    else:
        w.field_value = "" if value is None else value
    w.update()


def set_by_name(doc: fitz.Document, values: dict) -> int:
    n = 0
    for f in list_fields(doc):
        if f.name in values:
            v = values[f.name]
            if f.kind == fitz.PDF_WIDGET_TYPE_RADIOBUTTON:
                v = (str(v) == f.on_state)
            set_value(doc, f.page, f.xref, v)
            n += 1
    return n


def values(doc: fitz.Document) -> dict:
    out = {}
    for f in list_fields(doc):
        if f.kind == fitz.PDF_WIDGET_TYPE_RADIOBUTTON:
            if f.value in (True, f.on_state) or (f.value and f.value != "Off"):
                out[f.name] = f.on_state
            else:
                out.setdefault(f.name, "Off")
        elif f.kind not in (fitz.PDF_WIDGET_TYPE_SIGNATURE, fitz.PDF_WIDGET_TYPE_BUTTON):
            out[f.name] = f.value
    return out


def add_field(page: fitz.Page, rect, kind: str, name: str, choices: list[str] | None = None,
              value=None, fontsize: float = 0, required: bool = False, tooltip: str = "") -> int:
    w = fitz.Widget()
    w.field_type = CREATE_TYPES[kind]
    w.field_name = name
    w.rect = fitz.Rect(rect)
    w.text_fontsize = fontsize
    w.border_color = (0.4, 0.4, 0.4)
    w.border_width = 1
    if tooltip:
        w.field_label = tooltip
    if choices and w.field_type in (fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.PDF_WIDGET_TYPE_LISTBOX):
        w.choice_values = choices
    if value is not None:
        w.field_value = value
    if required:
        w.field_flags |= 2
    a = page.add_widget(w)
    return a.xref


def delete_field(doc: fitz.Document, page: int, xref: int) -> None:
    pg, w = _widget(doc, page, xref)
    if w is not None:
        pg.delete_widget(w)


def reset(doc: fitz.Document) -> None:
    for f in list_fields(doc):
        if f.kind in (fitz.PDF_WIDGET_TYPE_SIGNATURE, fitz.PDF_WIDGET_TYPE_BUTTON):
            continue
        empty = False if f.kind in (fitz.PDF_WIDGET_TYPE_CHECKBOX, fitz.PDF_WIDGET_TYPE_RADIOBUTTON) else ""
        set_value(doc, f.page, f.xref, empty)


def flatten(doc: fitz.Document) -> None:
    doc.bake(annots=False, widgets=True)


# ---------- data exchange ----------
def export_xfdf(doc: fitz.Document, path: str, pdf_name: str = "") -> None:
    ns = "http://ns.adobe.com/xfdf/"
    ET.register_namespace("", ns)
    root = ET.Element(f"{{{ns}}}xfdf", {"xml:space": "preserve"})
    fields = ET.SubElement(root, f"{{{ns}}}fields")
    for name, val in values(doc).items():
        f = ET.SubElement(fields, f"{{{ns}}}field", {"name": name})
        v = ET.SubElement(f, f"{{{ns}}}value")
        v.text = "" if val is None else ("Yes" if val is True else "Off" if val is False else str(val))
    if pdf_name:
        ET.SubElement(root, f"{{{ns}}}f", {"href": pdf_name})
    ET.ElementTree(root).write(path, encoding="UTF-8", xml_declaration=True)


def import_xfdf(doc: fitz.Document, path: str) -> int:
    tree = ET.parse(path)
    vals = {}
    for f in tree.iter():
        if f.tag.endswith("field") and "name" in f.attrib:
            v = next((c for c in f if c.tag.endswith("value")), None)
            if v is not None:
                vals[f.attrib["name"]] = v.text or ""
    return set_by_name(doc, vals)


def export_json(doc: fitz.Document, path: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(values(doc), fh, indent=2, ensure_ascii=False, default=str)


def import_json(doc: fitz.Document, path: str) -> int:
    with open(path, encoding="utf-8") as fh:
        return set_by_name(doc, json.load(fh))
