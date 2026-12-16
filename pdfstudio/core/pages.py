"""Page organisation: rotate, delete, reorder, insert, extract, split, crop, page labels."""
from __future__ import annotations

import os
from typing import Iterable, Sequence

import pymupdf as fitz

PAPER = {
    "A3": (841.89, 1190.55), "A4": (595.28, 841.89), "A5": (419.53, 595.28),
    "Letter": (612, 792), "Legal": (612, 1008), "Tabloid": (792, 1224),
}


def parse_ranges(spec: str, count: int) -> list[int]:
    """'1-3,5,8-' -> zero-based indices. Empty spec means all pages."""
    spec = (spec or "").strip()
    if not spec:
        return list(range(count))
    out: list[int] = []
    for part in spec.replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start = int(a) if a else 1
            end = int(b) if b else count
            if start > end:
                rng = range(start, end - 1, -1)
            else:
                rng = range(start, end + 1)
            out.extend(i - 1 for i in rng)
        else:
            out.append(int(part) - 1)
    bad = [i + 1 for i in out if i < 0 or i >= count]
    if bad:
        raise ValueError(f"Page {bad[0]} does not exist (document has {count} pages)")
    return out


def rotate(doc: fitz.Document, indices: Iterable[int], delta: int) -> None:
    for i in indices:
        page = doc[i]
        page.set_rotation((page.rotation + delta) % 360)


def delete(doc: fitz.Document, indices: Iterable[int]) -> None:
    idx = sorted(set(indices))
    if len(idx) >= doc.page_count:
        raise ValueError("A document must keep at least one page")
    doc.delete_pages(idx)


def reorder(doc: fitz.Document, order: Sequence[int]) -> None:
    """Rearrange pages: order lists old indices in their new sequence (may repeat or omit)."""
    doc.select(list(order))


def move(doc: fitz.Document, indices: Sequence[int], to: int) -> list[int]:
    """Move the given pages so that they start at position `to`. Returns their new indices."""
    sel = sorted(set(indices))
    rest = [i for i in range(doc.page_count) if i not in sel]
    to = max(0, min(to, len(rest)))
    order = rest[:to] + sel + rest[to:]
    doc.select(order)
    return list(range(to, to + len(sel)))


def reverse(doc: fitz.Document) -> None:
    doc.select(list(range(doc.page_count - 1, -1, -1)))


def duplicate(doc: fitz.Document, indices: Sequence[int]) -> None:
    sel = sorted(set(indices))
    at = sel[-1] + 1
    for k, i in enumerate(sel):
        doc.fullcopy_page(i, at + k if at + k < doc.page_count else -1)


def insert_blank(doc: fitz.Document, at: int, width: float, height: float, count: int = 1) -> None:
    for k in range(count):
        doc.new_page(pno=at + k if at + k < doc.page_count else -1, width=width, height=height)


def insert_file(doc: fitz.Document, path: str, at: int, password: str | None = None) -> int:
    from .document import load_any
    other = load_any(path, password)
    try:
        n = other.page_count
        doc.insert_pdf(other, start_at=at if at < doc.page_count else -1)
        return n
    finally:
        other.close()


def extract(doc: fitz.Document, indices: Sequence[int]) -> fitz.Document:
    new = fitz.open()
    for i in indices:
        new.insert_pdf(doc, from_page=i, to_page=i)
    new.set_metadata({k: v for k, v in (doc.metadata or {}).items()
                      if k in ("title", "author", "subject", "keywords") and v})
    return new


def split_every(doc: fitz.Document, n: int, outdir: str, stem: str) -> list[str]:
    paths = []
    width = len(str((doc.page_count + n - 1) // n))
    for part, start in enumerate(range(0, doc.page_count, n), 1):
        sub = fitz.open()
        sub.insert_pdf(doc, from_page=start, to_page=min(start + n, doc.page_count) - 1)
        p = os.path.join(outdir, f"{stem}-part{part:0{width}d}.pdf")
        sub.save(p, garbage=3, deflate=True)
        sub.close()
        paths.append(p)
    return paths


def split_by_bookmarks(doc: fitz.Document, outdir: str, stem: str) -> list[str]:
    toc = [t for t in doc.get_toc() if t[0] == 1 and t[2] > 0]
    if not toc:
        raise ValueError("This document has no top-level bookmarks to split on")
    starts = sorted({t[2] - 1 for t in toc})
    if starts[0] != 0:
        starts.insert(0, 0)
    titles = {t[2] - 1: t[1] for t in toc}
    paths = []
    for k, s in enumerate(starts):
        e = (starts[k + 1] if k + 1 < len(starts) else doc.page_count) - 1
        sub = fitz.open()
        sub.insert_pdf(doc, from_page=s, to_page=e)
        safe = "".join(c for c in titles.get(s, f"part{k + 1}") if c.isalnum() or c in " -_").strip()[:60] or f"part{k + 1}"
        p = os.path.join(outdir, f"{stem}-{k + 1:02d}-{safe}.pdf")
        sub.save(p, garbage=3, deflate=True)
        sub.close()
        paths.append(p)
    return paths


def split_by_size(doc: fitz.Document, max_bytes: int, outdir: str, stem: str) -> list[str]:
    """Split into files no larger than max_bytes where possible (single huge pages stay alone)."""
    paths: list[str] = []
    start = 0
    part = 1
    while start < doc.page_count:
        end = start
        best = None
        while end < doc.page_count:
            sub = fitz.open()
            sub.insert_pdf(doc, from_page=start, to_page=end)
            data = sub.tobytes(garbage=3, deflate=True)
            sub.close()
            if len(data) > max_bytes and end > start:
                break
            best = (end, data)
            end += 1
        end, data = best
        p = os.path.join(outdir, f"{stem}-part{part:02d}.pdf")
        with open(p, "wb") as fh:
            fh.write(data)
        paths.append(p)
        start = end + 1
        part += 1
    return paths


def crop(doc: fitz.Document, indices: Iterable[int], left: float, top: float, right: float, bottom: float) -> None:
    """Trim margins (points) from the visible area of each page (unrotated page sides)."""
    for i in indices:
        page = doc[i]
        mb = page.mediabox
        cb = page.cropbox
        r = fitz.Rect(cb.x0 + left, cb.y0 + top, cb.x1 - right, cb.y1 - bottom) & mb
        if r.is_empty or r.width < 10 or r.height < 10:
            raise ValueError(f"Margins are larger than page {i + 1}")
        page.set_cropbox(r)


def reset_crop(doc: fitz.Document, indices: Iterable[int]) -> None:
    for i in indices:
        doc[i].set_cropbox(doc[i].mediabox)


def resize(doc: fitz.Document, indices: Iterable[int], width: float, height: float) -> None:
    """Scale page content to fit a new paper size (keeps aspect ratio, centred)."""
    src = fitz.open("pdf", doc.tobytes())
    for i in sorted(set(indices), reverse=True):
        rot = src[i].rotation
        doc.delete_page(i)
        page = doc.new_page(pno=i, width=width, height=height)
        page.show_pdf_page(page.rect, src, i, keep_proportion=True, rotate=-rot if rot else 0)
    src.close()


def n_up(doc: fitz.Document, per_sheet: int, paper: tuple[float, float]) -> fitz.Document:
    """Impose 2, 4, 6, 9 or 16 pages per sheet."""
    grid = {2: (2, 1), 4: (2, 2), 6: (3, 2), 9: (3, 3), 16: (4, 4)}[per_sheet]
    w, h = paper
    if per_sheet in (2, 6):
        w, h = max(w, h), min(w, h)   # landscape sheet
    cols, rows = grid
    out = fitz.open()
    cw, ch = w / cols, h / rows
    for start in range(0, doc.page_count, per_sheet):
        sheet = out.new_page(width=w, height=h)
        for k in range(per_sheet):
            i = start + k
            if i >= doc.page_count:
                break
            r, c = divmod(k, cols)
            cell = fitz.Rect(c * cw, r * ch, (c + 1) * cw, (r + 1) * ch) + (6, 6, -6, -6)
            sheet.show_pdf_page(cell, doc, i)
    return out


def set_page_labels(doc: fitz.Document, rules: list[dict]) -> None:
    """rules: [{'startpage':0,'prefix':'','style':'r','firstpagenum':1}, ...] (style D,r,R,a,A)."""
    doc.set_page_labels(rules)
