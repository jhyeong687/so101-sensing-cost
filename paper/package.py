"""Publish the compiled report and pack its editable source with the print figures."""
import re
from pathlib import Path
from shutil import copyfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

paper = Path(__file__).resolve().parent
tex = (paper / "manuscript.tex").read_text()
figures = re.findall(r"\\includegraphics\[[^\]]*\]\{(figures/[^}]+\.pdf)\}", tex)
if not figures or any(not (paper / name).is_file() for name in figures):
    raise ValueError("The manuscript must reference existing PDF figures.")
figures = list(dict.fromkeys(figures))
files = ["manuscript.tex", "build.sh", "references.bib", "IEEEtran.cls", "README.md", *figures]
release = paper.parent / "docs/research"
for filename in ("manuscript.pdf", "Selective Sensing and the Cost of Completing a Robot Task.pdf"):
    copyfile(paper / "manuscript.pdf", release / filename)

with ZipFile(release / "manuscript-source.zip", "w") as bundle:
    for name in files:
        entry = ZipInfo(name, date_time=(2026, 12, 2, 0, 0, 0))
        entry.compress_type = ZIP_DEFLATED
        bundle.writestr(entry, (paper / name).read_bytes())
