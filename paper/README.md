# Selective Sensing and the Cost of Completing a Robot Task

This four-scene paired pilot compares complete SO-ARM101 episodes. Each of four tasks contributed one scene per condition. Usage covers 112 model decisions. The model ran through a subscription session. The report uses the frozen Standard API tariff to estimate what those decisions would cost.

[Read the PDF](../docs/research/manuscript.pdf) · [한국어 해설과 실행 영상](https://jhyeong687.github.io/so101-sensing-cost/research/) · [Frozen episode ledgers](../experiments/2026-12-02/)

**공동 제1저자**　Jinhyeong Lee · Dowon Kim · Sia Park · Seunghyeon Park · Donggeun Choi (동등 기여)

The downloadable source ZIP includes the LaTeX article, bibliography, conference class and all print figures. After extracting the ZIP, run `sh build.sh` in that directory or set `manuscript.tex` as the main document in Overleaf. The figure-generation scripts and raw evidence are in the repository.

## RSS format

The named public manuscript uses the conference class bundled with the [official RSS LaTeX template](https://roboticsconference.org/docs/paper-template-latex.tar.gz) and its Times, numbered natbib and plainnat settings. [RSS author instructions](https://roboticsconference.org/information/cfp/). Template archive SHA-256: ffc8b8053bd218ba9be4c93a569de4c2f36c7f70ae8d2245c747611bed697271.

## Rebuild

Run these commands from the repository root. The pre-rendered figures under this directory are sufficient to compile the report with a TeX distribution that includes pdfLaTeX, BibTeX, natbib and the standard graphics packages.

    sh paper/build.sh
    python3 paper/package.py

To rebuild the figures from the published evidence, use Python with NumPy, Matplotlib 3.9 or later, Pillow and CairoSVG. The audio figure also requires FFmpeg.

    python paper/make_paired_figure.py
    python paper/make_sensor_figures.py
    python paper/make_pipeline_figure.py
    python paper/make_audio_memory_figures.py

The scripts read per-episode cost ledgers, archived request images and the 100 Hz simulated tactile arrays. They emit PDF for print and SVG for the project page. The online player follows simulation time. The adjacent elapsed-time readout and downloadable wall-clock film include model-response waits.
