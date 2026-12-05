# When a Robot Needs to Sense

[Paper PDF](../../../docs/sensing-feedback/When-a-Robot-Needs-to-Sense.pdf) · [LaTeX and figures](../../../docs/sensing-feedback/When-a-Robot-Needs-to-Sense-Source.zip) · [Project page and task replays](https://jhyeong687.github.io/so101-sensing-cost/sensing-feedback/)

The paper examines how returning sensors separately or at the endpoint of a robot movement changes the cost of finishing a manipulation. The full-task comparison assigns 16 MuJoCo scenes to three interfaces. The same subscription model makes the decisions in each arm. Each trajectory has its own instructions, requests, sensor captures, native model usage and independent physical grading.

| Evidence | What can be verified |
| --- | --- |
| [Matched full-task comparison](../subscription-study/) | Assigned scene and condition, outcome, action count, elapsed time, tokens and cost per completion |
| [Seven-group input measurements](../input-study/) | What the older pilot delivered, which inputs history repeated, and what adding a group changes in matched requests |
| [Observed model grip decisions](../subscription-study/acoustic-actions.csv) and [acoustic redecision controls](../redecision-study/audio/) | First grip, subsequent sound window and final physical response when a previous observation is reused |
| [Post-rejection observation](../subscription-study/recovery-actions.csv) | Matched next actions after a rejected move, with or without the requested stationary observations |
| [Thermal endpoint](../thermal-study/) and [camera occlusion](../thermal-staging/) | Temperature at the first immersion under different delays and arm postures |
| [Encoding](../encoding-study/), [depth](../depth-study/), [grip acoustics](../audio-action-study/) and [compound tasks](../redecision-study/) | Which sensor interventions change a physical outcome under deterministic controllers |

The historical four-pair pilot has its own cohort and rate-card analysis. All reported dollar amounts are tariff equivalents of observable token usage. The [study usage ledger](../subscription-study/study-usage.csv) reports completed calls, input, output, cache and tariff equivalents separately for each experiment and for engineering checks. Model waiting time is measured on the client wall clock. Motion and sensor capture use the simulation clock.

Run `sh experiments/2026-12-05/paper/build.sh` from the repository root after generating the registered and supplementary analyses. The script stages the conference class, checks the two-pass compilation, and writes the named PDF and source archive. An extracted copy of the source archive builds independently with two passes of `pdflatex manuscript.tex`.
