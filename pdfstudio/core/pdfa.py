"""PDF/A archiving via Ghostscript, plus validation (veraPDF when installed, otherwise a basic check)."""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pymupdf as fitz

_WIN_GS = [r"C:\Program Files\gs\gs*\bin\gswin64c.exe", r"C:\Program Files (x86)\gs\gs*\bin\gswin32c.exe"]


def ghostscript_exe() -> str | None:
    env = os.environ.get("PDFSTUDIO_GS")
    if env and os.path.exists(env):
        return env
    for name in ("gswin64c", "gswin32c", "gs"):
        p = shutil.which(name)
        if p:
            return p
    for pattern in _WIN_GS + ["/opt/homebrew/bin/gs", "/usr/local/bin/gs"]:
        hits = sorted(glob.glob(pattern))
        if hits:
            return hits[-1]
    return None


def verapdf_exe() -> str | None:
    for name in ("verapdf", "verapdf.bat"):
        p = shutil.which(name)
        if p:
            return p
    for p in [r"C:\Program Files\veraPDF\verapdf.bat", os.path.expanduser("~/verapdf/verapdf")]:
        if os.path.exists(p):
            return p
    return None


def _srgb_icc(folder: str) -> str:
    """Write an sRGB ICC profile to folder and return its path."""
    path = os.path.join(folder, "sRGB.icc")
    try:
        from PIL import ImageCms
        prof = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
        Path(path).write_bytes(prof.tobytes())
        return path
    except Exception:
        pass
    gs = ghostscript_exe()
    if gs:
        root = Path(gs).resolve().parent.parent
        for cand in list(root.rglob("srgb.icc"))[:1] + list(Path("/usr/share/ghostscript").rglob("srgb.icc"))[:1]:
            shutil.copy(cand, path)
            return path
    raise RuntimeError("No sRGB colour profile found (install Pillow or Ghostscript's iccprofiles).")


def _ps_string(s: str) -> str:
    return s.replace("\\", "/").replace("(", "\\(").replace(")", "\\)")


def convert(src: str, dst: str, part: int = 2, title: str = "", timeout: int = 900) -> str:
    """Convert src to PDF/A-1b, 2b or 3b with Ghostscript."""
    gs = ghostscript_exe()
    if not gs:
        raise RuntimeError("Ghostscript is not installed. It is needed for PDF/A conversion (see README).")
    with tempfile.TemporaryDirectory() as tmp:
        icc = _srgb_icc(tmp)
        title = title or Path(src).stem
        defps = os.path.join(tmp, "PDFA_def.ps")
        Path(defps).write_text(f"""%!
/ICCProfile ({_ps_string(icc)}) def
[/Title ({_ps_string(title)}) /DOCINFO pdfmark
[/_objdef {{icc_PDFA}} /type /stream /OBJ pdfmark
[{{icc_PDFA}} <</N 3>> /PUT pdfmark
[{{icc_PDFA}} ICCProfile (r) file /PUT pdfmark
[/_objdef {{OutputIntent_PDFA}} /type /dict /OBJ pdfmark
[{{OutputIntent_PDFA}} <<
  /Type /OutputIntent
  /S /GTS_PDFA1
  /DestOutputProfile {{icc_PDFA}}
  /OutputConditionIdentifier (sRGB IEC61966-2.1)
  /Info (sRGB IEC61966-2.1)
>> /PUT pdfmark
[{{Catalog}} <</OutputIntents [ {{OutputIntent_PDFA}} ]>> /PUT pdfmark
""", encoding="latin-1")
        out_tmp = os.path.join(tmp, "out.pdf")
        cmd = [gs, f"-dPDFA={part}", "-dBATCH", "-dNOPAUSE", "-dNOOUTERSAVE", "-dQUIET",
               "-sDEVICE=pdfwrite", "-sColorConversionStrategy=RGB", "-sProcessColorModel=DeviceRGB",
               "-dPDFACompatibilityPolicy=1", "-dEmbedAllFonts=true", "-dSubsetFonts=true",
               "-dCompatibilityLevel=1.4" if part == 1 else "-dCompatibilityLevel=1.7",
               f"--permit-file-read={tmp.replace(os.sep, '/')}/",
               f"-sOutputFile={out_tmp}", defps, src]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode != 0 or not os.path.exists(out_tmp):
            raise RuntimeError("Ghostscript could not convert the file:\n" + (proc.stderr or proc.stdout)[-2000:])
        shutil.copy(out_tmp, dst)
    return dst


def validate(path: str, timeout: int = 600) -> tuple[bool | None, str, str]:
    """Returns (passed, tool, report). passed is None when only a basic check was possible."""
    vp = verapdf_exe()
    if vp:
        proc = subprocess.run([vp, "--format", "text", path], capture_output=True, text=True, timeout=timeout)
        text = proc.stdout + proc.stderr
        passed = "PASS" in text and "FAIL" not in text
        return passed, "veraPDF", text
    return None, "basic check", basic_check(path)


def basic_check(path: str) -> str:
    """Checks the main PDF/A requirements we can see without a full validator."""
    doc = fitz.open(path)
    lines = []
    try:
        xmp = doc.get_xml_metadata() or ""
        part = None
        if "pdfaid:part" in xmp:
            import re
            m = re.search(r"pdfaid:part[>=\"']+\s*(\d)", xmp)
            part = m.group(1) if m else "?"
        lines.append(("PDF/A identification in XMP metadata", bool(part), f"part {part}" if part else "missing"))
        cat = doc.pdf_catalog()
        oi = doc.xref_get_key(cat, "OutputIntents")
        lines.append(("Output intent (colour profile)", oi[0] != "null", ""))
        lines.append(("Not encrypted", not doc.is_encrypted and not (doc.metadata or {}).get("encryption"), ""))
        missing = set()
        for page in doc:
            for f in page.get_fonts(full=True):
                if f[1] in ("n/a", "") and f[2] != "Type3":
                    missing.add(f[3])
        lines.append(("All fonts embedded", not missing, ", ".join(sorted(missing))[:200]))
        js = any("JavaScript" in (doc.xref_object(x, compressed=True) or "") for x in range(1, min(doc.xref_length(), 5000)))
        lines.append(("No JavaScript", not js, ""))
        lines.append(("No embedded files (PDF/A-1/2)", doc.embfile_count() == 0, "allowed in PDF/A-3"))
    finally:
        doc.close()
    out = ["Basic PDF/A check (install veraPDF for a full ISO 19005 validation):", ""]
    for name, ok, note in lines:
        out.append(f"{'OK  ' if ok else 'FAIL'}  {name}" + (f"  ({note})" if note else ""))
    return "\n".join(out)
