# PyInstaller build file.  Run from the project root:  pyinstaller packaging/pdfstudio.spec
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

root = Path(SPECPATH).parent
hidden = (collect_submodules("pyhanko") + collect_submodules("pyhanko_certvalidator")
          + collect_submodules("pdf2docx") + ["pymupdf4llm"])
datas = [(str(root / "pdfstudio" / "assets"), "pdfstudio/assets")]
datas += collect_data_files("pyhanko") + collect_data_files("pymupdf4llm")

a = Analysis([str(root / "packaging" / "launcher.py")], pathex=[str(root)], datas=datas,
             hiddenimports=hidden, excludes=["tkinter", "matplotlib", "IPython"])
pyz = PYZ(a.pure)
icon = str(root / "packaging" / ("icon.ico" if sys.platform == "win32" else "icon.png"))
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="PDFStudio", console=False, icon=icon)
coll = COLLECT(exe, a.binaries, a.datas, name="PDFStudio")
if sys.platform == "darwin":
    app = BUNDLE(coll, name="PDF Studio.app", icon=icon, bundle_identifier="org.pdfstudio.app",
                 info_plist={"CFBundleDocumentTypes": [{"CFBundleTypeName": "PDF document",
                                                        "CFBundleTypeRole": "Editor",
                                                        "LSItemContentTypes": ["com.adobe.pdf"]}],
                             "NSHighResolutionCapable": True})
