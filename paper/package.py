"""Pack the editable report with every pre-rendered figure used by the TeX source."""
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

paper = Path(__file__).resolve().parent
tex = (paper / "manuscript.tex").read_text()
figures = re.findall(r"\\includegraphics\[[^\]]*\]\{(figures/[^}]+\.pdf)\}", tex)
if len(set(figures)) != 8:
    raise ValueError("Expected eight distinct report figures.")
files = ["manuscript.tex", "build.sh", "references.bib", "IEEEtran.cls", "README.md", *figures]
with ZipFile(paper.parent / "docs/research/manuscript-source.zip", "w") as bundle:
    for name in files:
        entry = ZipInfo(name, date_time=(2026, 12, 2, 0, 0, 0))
        entry.compress_type = ZIP_DEFLATED
        bundle.writestr(entry, (paper / name).read_bytes())
