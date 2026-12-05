#!/bin/sh
set -eu
src=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$src/../../.." && pwd)
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT
PATH="$root/work/rss-template/TinyTeX/bin/universal-darwin:$PATH"
export PATH
cp "$src/manuscript.tex" "$src/cohort-abstract.tex" "$src/registered-results.tex" "$src/supplementary-results.tex" "$build/"
cp "$src/../subscription-study/registered-comparison.pdf" "$build/"
cp "$src/../input-study/sensor-token-cost.pdf" "$build/"
cp "$root/paper/IEEEtran.cls" "$root/paper/figures/task-scenes.pdf" "$build/"
cp "$src/../input-study/seven-inputs.pdf" "$src/../thermal-study/hot-entry.pdf" "$src/../encoding-study/yield-encoding.pdf" "$src/../thermal-staging/staging-views.pdf" "$build/"
cp "$src/feedback-actions.pdf" "$build/"
cd "$build"
for pass in 1 2; do
    pdflatex -halt-on-error -interaction=nonstopmode manuscript.tex >build.log || { tail -35 build.log; exit 1; }
done
if grep -E 'Overfull|Citation.*undefined|Reference.*undefined' build.log; then exit 1; fi
dest="$root/docs/sensing-feedback"
mkdir -p "$dest"
cp manuscript.pdf "$dest/When-a-Robot-Needs-to-Sense.pdf"
zip -qj "$build/When-a-Robot-Needs-to-Sense-Source.zip" manuscript.tex cohort-abstract.tex registered-results.tex supplementary-results.tex registered-comparison.pdf sensor-token-cost.pdf IEEEtran.cls task-scenes.pdf seven-inputs.pdf hot-entry.pdf yield-encoding.pdf staging-views.pdf feedback-actions.pdf
cp "$build/When-a-Robot-Needs-to-Sense-Source.zip" "$dest/"
pdfinfo "$dest/When-a-Robot-Needs-to-Sense.pdf" | grep -E 'Pages:|Page size:'
