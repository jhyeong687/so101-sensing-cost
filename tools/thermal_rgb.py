"""Record a virtual RGB reference on the fixed MLX90640 rays at each frame end."""
import json

import mujoco as mj
import numpy as np
from PIL import Image

from preview_rig import render_view
from sensors import THERMAL_FOV_DEG, THERMAL_HALF_FOV_TAN, visual_options

TILE = (384, 288)
COLUMNS = 6
RENDER_HEIGHT = 360


class ThermalRGB:
    def __init__(self, model):
        self.camera = model.camera("mlx90640").id
        self.options = visual_options()
        self.tan_x, self.tan_y = THERMAL_HALF_FOV_TAN
        self.width = int(np.ceil(RENDER_HEIGHT * self.tan_x / self.tan_y))
        self.renderer = mj.Renderer(model, width=self.width, height=RENDER_HEIGHT)
        self.times = []
        self.frames = []
        self.position = self.basis = None

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.renderer.close()

    def capture(self, data, at):
        if self.times and at <= self.times[-1]:
            raise ValueError("Thermal reference frames must be captured in order")
        position = data.cam_xpos[self.camera]
        basis = data.cam_xmat[self.camera].reshape(3, 3)
        if self.position is None:
            self.position, self.basis = position.copy(), basis.copy()
        np.testing.assert_array_equal(position, self.position)
        np.testing.assert_array_equal(basis, self.basis)

        frame = render_view(self.renderer, data, self.options, position,
                            position - basis[:, 2], basis[:, 1], self.tan_y)
        # Compensate for the fractional viewport width before mapping to the
        # square-cell 32×24 display grid. Optical FOV is kept on both axes.
        exact_width = RENDER_HEIGHT * self.tan_x / self.tan_y
        inset = (self.width - exact_width) / 2
        frame = frame.resize(TILE, Image.Resampling.LANCZOS,
                             box=(inset, 0, self.width - inset, RENDER_HEIGHT))
        self.frames.append(frame)
        self.times.append(at)

    def save(self, folder):
        w, h = TILE
        atlas = Image.new("RGB", (COLUMNS*w, ((len(self.frames)+COLUMNS-1)//COLUMNS)*h))
        for i, frame in enumerate(self.frames):
            atlas.paste(frame, (w*(i%COLUMNS), h*(i//COLUMNS)))
        atlas.save(folder/"aligned-rgb.webp", quality=87, method=6)
        document = dict(camera="mlx90640", origin_m=self.position.tolist(),
                        basis_right_up_back=self.basis.tolist(), fov_xy_deg=THERMAL_FOV_DEG,
                        frames_s=self.times, tile_px=TILE, columns=COLUMNS)
        (folder/"aligned-rgb.json").write_text(json.dumps(document,separators=(",",":"))+"\n")
