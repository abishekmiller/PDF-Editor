"""Metadata, bookmarks, attachments, document comparison and accessibility checks."""
from __future__ import annotations

import difflib
import html
import os
from pathlib import Path

import pymupdf as fitz

META_KEYS = ["title", "author", "subject", "keywords", "creator", "producer"]


# ---------- metadata ----------
def get_metadata(doc: fitz.Document) -> dict:
    m = dict(doc.metadata or {})
    m["language"] = get_language(doc)
    return m


def set_metadata(doc: fitz.Document, values: dict) -> None:
    m = dict(doc.metadata or {})
    for k in META_KEYS:
        if k in values:
            m[k] = values[k]
    m["modDate"] = fitz.get_pdf_now()
    if not m.get("creationDate"):
        m["creationDate"] = m["modDate"]
    doc.set_metadata({k: v for k, v in m.items() if k in META_KEYS + ["creationDate", "modDate", "trapped"]})
    if "language" in values:
        set_language(doc, values["language"])


def get_language(doc: fitz.Document) -> str:
    t, v = doc.xref_get_key(doc.pdf_catalog(), "Lang")
    return v.strip("()") if t != "null" else ""


def set_language(doc: fitz.Document, lang: str) -> None:
    cat = doc.pdf_catalog()
    if lang:
        doc.xref_set_key(cat, "Lang", fitz.get_pdf_str(lang))
    else:
        doc.xref_set_key(cat, "Lang", "null")


def info_summary(doc: fitz.Document, path: str | None) -> list[tuple[str, str]]:
    m = doc.metadata or {}
    page = doc[0] if doc.page_count else None
    size = os.path.getsize(path) if path and os.path.exists(path) else None
    rows = [
        ("File", path or "Not saved yet"),
        ("File size", f"{size / 1024:,.1f} KB" if size else "-"),
        ("Pages", str(doc.page_count)),
        ("Page size", f"{page.rect.width:.0f} x {page.rect.height:.0f} pt "
                      f"({page.rect.width / 72 * 25.4:.0f} x {page.rect.height / 72 * 25.4:.0f} mm)" if page else "-"),
        ("PDF version", m.get("format", "")),
        ("Encryption", m.get("encryption") or "None"),
        ("Created", _date(m.get("creationDate", ""))),
        ("Modified", _date(m.get("modDate", ""))),
        ("Creator", m.get("creator", "")),
        ("Producer", m.get("producer", "")),
        ("Tagged (accessible)", "Yes" if is_tagged(doc) else "No"),
        ("Form fields", str(sum(1 for p in doc for _ in (p.widgets() or [])))),
        ("Attachments", str(doc.embfile_count())),
        ("Language", get_language(doc) or "-"),
    ]
    return rows


def _date(s: str) -> str:
    if s.startswith("D:") and len(s) >= 16:
        return f"{s[2:6]}-{s[6:8]}-{s[8:10]} {s[10:12]}:{s[12:14]}"
    return s


# ---------- bookmarks ----------
def get_bookmarks(doc: fitz.Document) -> list[list]:
    return doc.get_toc(simple=True)


def set_bookmarks(doc: fitz.Document, toc: list[list]) -> None:
    # Levels must start at 1 and grow by at most 1 each step.
    fixed, prev = [], 0
    for lvl, title, page in toc:
        lvl = max(1, min(lvl, prev + 1))
        fixed.append([lvl, title, max(1, min(page, doc.page_count))])
        prev = lvl
    doc.set_toc(fixed)


def bookmarks_from_headings(doc: fitz.Document, min_size_ratio: float = 1.25, max_levels: int = 3) -> int:
    """Create bookmarks from large-font lines (headings). Returns how many were added."""
    sizes = {}
    for page in doc:
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    sizes[round(s["size"])] = sizes.get(round(s["size"]), 0) + len(s["text"])
    if not sizes:
        return 0
    body = max(sizes, key=sizes.get)
    heading_sizes = sorted([s for s in sizes if s >= body * min_size_ratio], reverse=True)[:max_levels]
    if not heading_sizes:
        return 0
    toc = []
    for page in doc:
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                text = "".join(s["text"] for s in l["spans"]).strip()
                if not text or len(text) > 120:
                    continue
                size = round(max(s["size"] for s in l["spans"]))
                if size in heading_sizes:
                    toc.append([heading_sizes.index(size) + 1, text, page.number + 1])
    set_bookmarks(doc, toc)
    return len(toc)


# ---------- attachments ----------
def list_attachments(doc: fitz.Document) -> list[dict]:
    out = []
    for name in doc.embfile_names():
        info = doc.embfile_info(name)
        out.append({"name": name, "filename": info.get("filename", name), "size": info.get("size", 0),
                    "desc": info.get("desc", "")})
    return out


def add_attachment(doc: fitz.Document, path: str, desc: str = "") -> str:
    name = os.path.basename(path)
    base, n = name, 1
    while name in doc.embfile_names():
        n += 1
        name = f"{n}-{base}"
    doc.embfile_add(name, Path(path).read_bytes(), filename=os.path.basename(path), desc=desc)
    return name


def save_attachment(doc: fitz.Document, name: str, path: str) -> None:
    Path(path).write_bytes(doc.embfile_get(name))


def remove_attachment(doc: fitz.Document, name: str) -> None:
    doc.embfile_del(name)


# ---------- compare ----------
def compare(a: fitz.Document, b: fitz.Document, name_a: str = "Original", name_b: str = "Revised") -> tuple[str, dict]:
    """Text comparison page by page. Returns (HTML report, summary counts)."""
    rows = []
    changed = added = removed = 0
    n = max(a.page_count, b.page_count)
    for i in range(n):
        ta = a[i].get_text("text", sort=True).splitlines() if i < a.page_count else []
        tb = b[i].get_text("text", sort=True).splitlines() if i < b.page_count else []
        if ta == tb:
            continue
        changed += 1
        sm = difflib.SequenceMatcher(None, ta, tb)
        parts = []
        for op, a0, a1, b0, b1 in sm.get_opcodes():
            if op == "equal":
                continue
            for line in ta[a0:a1]:
                removed += 1
                parts.append(f'<div class="del">− {html.escape(line)}</div>')
            for line in tb[b0:b1]:
                added += 1
                parts.append(f'<div class="add">+ {html.escape(line)}</div>')
        rows.append(f"<h2>Page {i + 1}</h2>" + "".join(parts))
    summary = {"pages_changed": changed, "lines_added": added, "lines_removed": removed,
               "pages_a": a.page_count, "pages_b": b.page_count}
    body = "".join(rows) or "<p>No text differences found.</p>"
    report = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Comparison</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:960px;margin:2em auto;padding:0 1em;color:#1a1a1a}}
h1{{font-size:26px}}h2{{font-size:18px;margin-top:2em;border-bottom:1px solid #ddd}}
.del{{background:#fde2df;color:#8a1c0d;padding:2px 6px;font-family:monospace;white-space:pre-wrap}}
.add{{background:#e1f3e4;color:#145a22;padding:2px 6px;font-family:monospace;white-space:pre-wrap}}
.sum{{display:flex;gap:2em;font-size:15px}}.sum b{{display:block;font-size:28px}}</style></head><body>
<h1>{html.escape(name_a)} compared with {html.escape(name_b)}</h1>
<div class="sum"><div><b>{changed}</b>pages changed</div><div><b>{removed}</b>lines removed</div>
<div><b>{added}</b>lines added</div><div><b>{a.page_count} → {b.page_count}</b>pages</div></div>{body}</body></html>"""
    return report, summary


def visual_diff(a: fitz.Document, b: fitz.Document, dpi: int = 72) -> fitz.Document:
    """A PDF showing each revised page with changed areas tinted red."""
    from PIL import Image, ImageChops
    out = fitz.open()
    for i in range(min(a.page_count, b.page_count)):
        pa, pb = a[i].get_pixmap(dpi=dpi), b[i].get_pixmap(dpi=dpi)
        ia = Image.frombytes("RGB", (pa.width, pa.height), pa.samples)
        ib = Image.frombytes("RGB", (pb.width, pb.height), pb.samples).resize(ia.size)
        diff = ImageChops.difference(ia, ib).convert("L").point(lambda v: 255 if v > 40 else 0)
        red = Image.new("RGB", ia.size, (230, 40, 30))
        overlay = Image.composite(Image.blend(ib, red, 0.55), ib, diff)
        import io
        buf = io.BytesIO()
        overlay.save(buf, "PNG")
        page = out.new_page(width=b[i].rect.width, height=b[i].rect.height)
        page.insert_image(page.rect, stream=buf.getvalue())
    return out


# ---------- accessibility ----------
def is_tagged(doc: fitz.Document) -> bool:
    cat = doc.pdf_catalog()
    t, v = doc.xref_get_key(cat, "MarkInfo")
    if t == "null":
        return False
    return "true" in (doc.xref_get_key(cat, "MarkInfo/Marked")[1] or "")


def accessibility_check(doc: fitz.Document) -> list[tuple[str, bool, str]]:
    """Checks a subset of PDF/UA (ISO 14289) and WCAG requirements that can be read from the file."""
    cat = doc.pdf_catalog()
    title = (doc.metadata or {}).get("title", "")
    vp = doc.xref_get_key(cat, "ViewerPreferences/DisplayDocTitle")[1]
    struct = doc.xref_get_key(cat, "StructTreeRoot")[0] != "null"
    text_pages = sum(1 for p in doc if p.get_text("text").strip())
    fonts_missing = {f[3] for p in doc for f in p.get_fonts(full=True) if f[1] in ("n/a", "") and f[2] != "Type3"}
    imgs = sum(len(p.get_images()) for p in doc)
    return [
        ("Document is tagged (has a structure tree)", struct and is_tagged(doc),
         "Tags give screen readers headings, lists and reading order. Export from the source app with tags on."),
        ("Document title is set", bool(title.strip()), "Set it in File > Properties."),
        ("Title shown in the window bar", "true" in (vp or ""), "Fix with 'Fix simple issues'."),
        ("Document language is set", bool(get_language(doc)), "Set it in File > Properties, e.g. en-US."),
        ("Pages contain real text (not only scans)", text_pages == doc.page_count,
         f"{doc.page_count - text_pages} page(s) have no text: run OCR."),
        ("All fonts embedded", not fonts_missing, ", ".join(sorted(fonts_missing))[:200]),
        ("Bookmarks present for long documents", doc.page_count < 10 or bool(doc.get_toc()),
         "Add bookmarks or generate them from headings."),
        ("Images found (need alternative text in tags)", True, f"{imgs} image(s). Alt text needs a tagged PDF."),
        ("No security that blocks screen readers",
         not doc.is_encrypted or bool(doc.permissions & fitz.PDF_PERM_ACCESSIBILITY), ""),
    ]


def fix_simple_accessibility(doc: fitz.Document, title: str | None = None, lang: str | None = None) -> None:
    cat = doc.pdf_catalog()
    if title:
        m = dict(doc.metadata or {})
        m["title"] = title
        doc.set_metadata({k: v for k, v in m.items() if v})
    if lang:
        set_language(doc, lang)
    doc.xref_set_key(cat, "ViewerPreferences/DisplayDocTitle", "true")
