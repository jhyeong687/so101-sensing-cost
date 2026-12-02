#!/bin/sh
set -eu
paper_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
build_dir=$(mktemp -d)
trap 'rm -rf "$build_dir"' EXIT
cd "$paper_dir"
pdflatex -halt-on-error -interaction=nonstopmode -output-directory="$build_dir" manuscript.tex > "$build_dir/first.log" || { tail -30 "$build_dir/first.log"; exit 1; }
(cd "$build_dir" && BIBINPUTS="$paper_dir:" bibtex manuscript)
pdflatex -halt-on-error -interaction=nonstopmode -output-directory="$build_dir" manuscript.tex > "$build_dir/second.log"
pdflatex -halt-on-error -interaction=nonstopmode -output-directory="$build_dir" manuscript.tex > "$build_dir/final.log"
if grep -E 'Overfull|Citation.*undefined|Reference.*undefined' "$build_dir/final.log"; then exit 1; fi
cp "$build_dir/manuscript.pdf" "$paper_dir/manuscript.pdf"
