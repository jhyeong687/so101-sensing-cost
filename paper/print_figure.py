"""Export outlined print and dark-screen versions from the same figure."""
import re
from io import BytesIO
from pathlib import Path
import cairosvg

PAPER = Path(__file__).resolve().parent
# Only vector presentation colors are mapped. Sensor images retain their native colors.
SCREEN = {
    "#ffffff": "#151d1b", "#000000": "#dae4de", "#233547": "#97adc4",
    "#172320": "#e4ece6", "#172a24": "#e4ece6", "#517b18": "#b3eb65",
    "#2e7594": "#79c9e4", "#c9d2d8": "#5b6c79", "#8c9c97": "#728478",
    "#d5dedb": "#34433b", "#d6dfdb": "#53635d",
}
def publish_figure(fig, stem, print_version=True):
    web = PAPER.parent / "docs/research/figures"
    web.mkdir(exist_ok=True)
    svg = BytesIO()
    fig.savefig(svg, format="svg", metadata={"Date": None})
    data = svg.getvalue()
    if print_version:
        write_pdf(data, stem)
    screen = re.sub(r"(?<=: )#[0-9a-fA-F]{6}", lambda m: SCREEN.get(m[0].lower(),m[0]), data.decode())
    # Matplotlib omits black fills on outlined glyph groups; SVG otherwise inherits black.
    screen = screen.replace("<style type=\"text/css\">", '<style type="text/css">g[id^="text_"] {fill: #dae4de}\n', 1)
    (web / (stem + ".svg")).write_text("\n".join(s.rstrip() for s in screen.splitlines()) + "\n")

def write_pdf(svg, stem):
    dest = PAPER / "figures" / (stem + ".pdf")
    cairosvg.svg2pdf(bytestring=svg, write_to=str(dest))

def publish_print_only(fig, stem):
    svg = BytesIO()
    fig.savefig(svg, format="svg", metadata={"Date": None})
    write_pdf(svg.getvalue(), stem)
