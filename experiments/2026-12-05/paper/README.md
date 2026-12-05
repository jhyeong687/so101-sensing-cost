# When a Robot Needs to Sense

This six-page report presents the [historical model-input audit](../input-study/README.ko.md) and [motion-to-sensor timing and cost analysis](../input-study/decision-boundaries/README.ko.md), the [paired thermal-controller study](../thermal-study/), and the [held-out encoding experiment](../encoding-study/README.ko.md), with a [72-run thermal staging appendix](../thermal-staging/README.ko.md) and a [post hoc frequency diagnostic](../encoding-study/posthoc-frequency/README.ko.md). The registered three-interface direct-API comparison has no closed-loop episodes in this report.

[Read the PDF](../../../docs/sensing-feedback/When-a-Robot-Needs-to-Sense.pdf) · [Download the source and five figures](../../../docs/sensing-feedback/When-a-Robot-Needs-to-Sense-Source.zip) · [Read the LaTeX source](manuscript.tex)

From the repository root, run `sh experiments/2026-12-05/paper/build.sh`. The script uses the repository’s RSS conference class, TeX Live, Poppler `pdfinfo`, and `zip`. The source archive can also be built independently. Unpack it and run `pdflatex manuscript.tex` twice in the extracted directory.
