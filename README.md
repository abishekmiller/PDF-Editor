# PDF Studio

A desktop PDF editor for Windows, macOS and Linux. It runs entirely on your computer, and no files are uploaded anywhere.

Built with Python, Qt (PySide6) and MuPDF (PyMuPDF). It also uses pyHanko for digital signatures, Tesseract for OCR, Ghostscript for PDF/A and LibreOffice for Office files.

![PDF Studio main window](docs/screenshot.png)

## What it does

| Area | Features |
|---|---|
| **View** | Continuous scrolling, zoom, fit width or page, rotated pages, thumbnails, bookmarks, search with highlight, printing |
| **Comment** | Highlight, underline, strike-out, squiggly, sticky notes, text boxes, rectangles, ellipses, lines and arrows, freehand ink, polygons, stamps. You can move, resize, restyle, list, filter and export comments (txt/csv) |
| **Edit PDF** | Replace or delete existing lines of text, add text, images, links and file attachments, watermarks, headers and footers, page numbers, Bates numbering, background colour |
| **Pages** | Insert, delete, reorder (drag thumbnails), rotate, duplicate, extract, merge files, split (every N pages, by bookmarks or by size), crop, resize to a paper size, n-up, page labels |
| **Forms** | Fill, create and delete fields (text, checkbox, radio, dropdown, list, signature), reset, flatten, import and export XFDF and JSON |
| **Redaction** | Mark areas or search results, with built-in patterns (emails, phone numbers, SSNs, card numbers, IBANs, dates, URLs) and regular expressions. Text, image pixels and drawings under the marks are removed for good |
| **Protect** | Passwords and permissions (AES-256, AES-128, RC4), remove security, sanitise (metadata, scripts, hidden data) |
| **Digital signatures** | PAdES signing and certification with a .p12/.pfx digital ID, visible signature with your handwritten image, RFC 3161 timestamps, verification with a trusted-certificate list, creation of self-signed IDs |
| **Standards** | PDF/A-1b, 2b and 3b conversion with validation (veraPDF when installed). The accessibility check covers tags, language, title, alt text and bookmarks, with simple automatic fixes |
| **OCR** | Makes scanned pages searchable and selectable with an invisible text layer (Tesseract, any installed language) |
| **Convert** | **Open:** PDF, XPS, EPUB, CBZ, FB2, MOBI, SVG, images (PNG, JPG, TIFF, BMP, GIF…), Word, Excel, PowerPoint, ODF, RTF, TXT, HTML.<br>**Save as:** Word (.docx), Excel (.xlsx, from tables), ODT, RTF, PNG, JPG, TIFF, SVG, TXT, HTML, Markdown |
| **Tools** | Compress (presets), compare two documents (text report and visual diff), metadata, batch processing of whole folders, full undo and redo |

## Install and run from source

You need Python 3.10 or newer.

```bash
pip install -r requirements.txt
python -m pdfstudio              # open the editor
python -m pdfstudio file.pdf     # open a file
python -m pdfstudio cli --help   # command-line tools
```

Or install it as a program with `pip install .`. This gives you the `pdfstudio` and `pdfstudio-cli` commands.

### Optional external tools

The editor works without these. Each one enables extra features. They are found automatically if installed in the usual place. Otherwise set their paths in **Edit → Preferences**. **Help → External tools status** shows what was found.

| Tool | Enables | Windows | macOS | Linux (Debian/Ubuntu) |
|---|---|---|---|---|
| Tesseract | OCR | [UB Mannheim installer](https://github.com/UB-Mannheim/tesseract/wiki) | `brew install tesseract tesseract-lang` | `sudo apt install tesseract-ocr` (+ `tesseract-ocr-fra` etc.) |
| Ghostscript | PDF/A conversion | [ghostscript.com](https://ghostscript.com/releases/gsdnld.html) | `brew install ghostscript` | `sudo apt install ghostscript` |
| LibreOffice | Opening Office files, saving ODT or RTF | [libreoffice.org](https://www.libreoffice.org/download/) | `brew install --cask libreoffice` | `sudo apt install libreoffice` |
| veraPDF | Full PDF/A validation | [verapdf.org](https://verapdf.org/software/) | same | same |

## Build a standalone app

```bash
pip install -r requirements.txt pyinstaller
pyinstaller packaging/pdfstudio.spec
```

The output goes to `dist/`: `PDFStudio/PDFStudio.exe` on Windows, `PDF Studio.app` on macOS and `PDFStudio/PDFStudio` on Linux. PyInstaller cannot cross-compile, so build on each operating system.

There is an easier route. Push this project to GitHub and the included workflow (`.github/workflows/build.yml`) tests it, then builds all three versions. You can download them from the run's **Artifacts** section. Pushing a tag such as `v1.0.0` also attaches them to a GitHub release.

The builds are not code-signed. On Windows, SmartScreen will warn: choose **More info → Run anyway**. On macOS, right-click the app and choose **Open** the first time. To remove these warnings you need a code-signing certificate (Windows) and an Apple Developer ID with notarisation (macOS).

## Command line

```bash
pdfstudio-cli merge out.pdf a.pdf b.pdf
pdfstudio-cli split --every 1 in.pdf pages/
pdfstudio-cli ocr --lang eng+fra scan.pdf searchable.pdf
pdfstudio-cli compress in.pdf small.pdf
pdfstudio-cli pdfa --part 2 in.pdf archive.pdf
pdfstudio-cli encrypt --password secret --no-copy in.pdf locked.pdf
pdfstudio-cli redact --pattern email --text "Project X" in.pdf redacted.pdf
pdfstudio-cli make-id --name "Jane Doe" --password pw123456 me.p12
pdfstudio-cli sign --id me.p12 --password pw123456 --reason Approved in.pdf signed.pdf
pdfstudio-cli verify --trust me.cer signed.pdf
pdfstudio-cli convert report.docx report.pdf
pdfstudio-cli batch ocr scans/ out/
```

Run `pdfstudio-cli <command> --help` for every option. Commands also include `extract`, `rotate`, `decrypt`, `watermark`, `number`, `info` and more.

## Limits

These are the current limits:

- **Text editing works line by line.** You can replace or delete a line, and the new text uses a standard font matched in size and colour, not the original embedded font. Paragraphs do not reflow.
- **XFA forms** (dynamic LiveCycle forms) are not supported. Standard AcroForms are.
- **Signatures:** a self-signed ID shows as "intact but not trusted" to other people until they trust your `.cer` file. For legally recognised signatures, use an ID from a certificate authority. Smart cards and USB tokens (PKCS#11) are not wired in yet. Long-term validation needs a timestamp server.
- **Accessibility:** the app checks documents against PDF/UA basics and fixes simple issues (language, title, display title). It does not tag untagged documents.
- **PDF→Word conversion** is approximate for complex layouts.
- **Full re-saves:** any change saved after signing invalidates existing signatures. The app warns you first.
- **Size:** the packaged app is large (about 650 MB unpacked on Linux) because Word and Markdown export bring in OpenCV and ONNX Runtime.

## Tests

```bash
pip install pytest
QT_QPA_PLATFORM=offscreen pytest -q
```

Tests that need Tesseract, Ghostscript or LibreOffice are skipped when those tools are missing.

## Licence

GNU Affero General Public License v3.0 or later (see `LICENSE`). This is required because PyMuPDF/MuPDF is AGPL. If you distribute the app, or offer it over a network, you must make the source available under the same licence. To keep your own changes closed-source, buy a commercial MuPDF licence from Artifex, or swap in another PDF engine.
