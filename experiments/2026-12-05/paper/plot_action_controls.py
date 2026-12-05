"""Plot held-out physical actions from two independent sensor interventions."""
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
DEPTH = HERE.parent / 'depth-study'
SOUND = HERE.parent / 'audio-action-study'


def outcomes(axis, labels, parts, colors, legends, maximum):
    start = np.zeros(len(labels))
    positions = np.arange(len(labels))
    for values, color, legend in zip(parts, colors, legends):
        axis.barh(positions, values, left=start, height=.49, color=color, label=legend)
        for row, count in enumerate(values):
            if count:
                ink = 'white' if color in ('#17766e', '#4566a0', '#85542a') else '#17222b'
                axis.text(start[row] + count / 2, row, str(count), va='center', ha='center', fontsize=7.2, color=ink)
        start += values
    axis.set(yticks=positions, yticklabels=labels, xlim=(0, maximum), xticks=[0, maximum//2, maximum])
    axis.invert_yaxis()
    axis.tick_params(length=0, labelsize=7.3, pad=3)
    axis.spines[['top', 'right', 'left']].set_visible(False)
    axis.spines['bottom'].set_color('#b0b9b9')
    axis.legend(loc='upper left', bbox_to_anchor=(0, -.16), frameon=False, fontsize=7,
                borderaxespad=0, handlelength=1, labelspacing=.28)


def main():
    depth_results = json.loads((DEPTH / 'evaluation.json').read_bytes())
    with (SOUND / 'scores.csv').open() as stream:
        sound_results = {row['mode']: row for row in csv.DictReader(stream)}
    figure = plt.figure(figsize=(7.18, 2.60))
    outer = figure.add_gridspec(1, 3, left=.065, right=.99, bottom=.29, top=.77,
                                width_ratios=[1.02, 1.04, 1.07], wspace=.72)
    panel = outer[0].subgridspec(2, 2, hspace=.10, wspace=.04)
    seed = min(row['seed'] for row in depth_results['scenes'])
    pair = sorted((row for row in depth_results['scenes'] if row['seed'] == seed), key=lambda row: row['level'])
    depth_palette = plt.get_cmap('viridis').copy()
    depth_palette.set_over('#34414b')
    depth_palette.set_bad('#a8b1b6')
    for scene in pair:
        path = DEPTH / scene['files']
        row = scene['level']
        crop = np.s_[91:271, 178:462]
        rgb_axis = figure.add_subplot(panel[row, 0])
        depth_axis = figure.add_subplot(panel[row, 1])
        with Image.open(path.with_suffix('.png')) as image:
            rgb_axis.imshow(np.array(image)[crop])
        with np.load(path.with_suffix('.npz')) as arrays:
            depth_mm = arrays['rgb_registered_axial_m'][crop] * 1000
        depth_map = depth_axis.imshow(depth_mm, vmin=250, vmax=450, cmap=depth_palette, interpolation='nearest')
        rgb_axis.set_ylabel('Near' if row == 0 else 'Far', fontsize=7.5)
        for axis in (rgb_axis, depth_axis):
            axis.set_xticks([])
            axis.set_yticks([])
            axis.spines[:].set_visible(False)
        if row == 0:
            rgb_axis.set_title('RGB', fontsize=7.5, pad=2)
            depth_axis.set_title('Depth', fontsize=7.5, pad=2)
    legend = figure.colorbar(depth_map, cax=figure.add_axes([.085, .202, .13, .019]), orientation='horizontal', extend='max')
    legend.set_ticks([250, 450])
    legend.ax.tick_params(labelsize=6.7, length=2)
    legend.set_label('Axial depth (mm)', fontsize=7, labelpad=0)

    press = figure.add_subplot(outer[1])
    order = ['native', 'registered_palette', 'rgb_only', 'paired_swap']
    counts = depth_results['counts']
    parts = [[counts[key][grade] for key in order] for grade in ('success', 'miss', 'overstroke')]
    outcomes(press, ['Metric', 'PNG', 'RGB', 'Swapped'], parts,
             ['#17766e', '#c0cad0', '#85542a'], ['Safe press', 'Miss', 'Overstroke'], 16)
    grip = figure.add_subplot(outer[2])
    order = ['coherent', 'shell_muted', 'other_layout', 'always_hold', 'always_release']
    parts = [[int(sound_results[key][field]) for key in order] for field in ('damaged_safely_released', 'intact_held')]
    outcomes(grip, ['Paired', 'Muted', 'Donor', 'Hold', 'Release'], parts,
             ['#4566a0', '#94c1bd'], ['Yielded and released', 'Intact and held'], 12)
    for x, title in ((.04, 'Matched views'), (.40, 'Press outcomes'), (.74, 'Correct grip outcomes')):
        figure.text(x, .92, title, size=9, weight='bold', ha='left')
    figure.savefig(HERE / 'feedback-actions.pdf', bbox_inches='tight', pad_inches=.04)
    plt.close(figure)


if __name__ == '__main__':
    main()
