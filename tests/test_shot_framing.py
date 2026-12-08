import unittest

from render import shot_framing


class ShotFramingTests(unittest.TestCase):
    def test_path_stays_inside_source_at_extreme_frame_centers(self):
        move = [[1, 0, 0], [1.25, 1, 1]]
        shot_framing.validate({"mode": "still_fx", "camera_move": move})
        for index in range(11):
            zoom, x, y = shot_framing.camera(move, index, 11, 1280, 720)
            self.assertLessEqual(x, 0)
            self.assertLessEqual(y, 0)
            self.assertGreaterEqual(1280 * zoom + x, 1280 - 1e-9)
            self.assertGreaterEqual(720 * zoom + y, 720 - 1e-9)
        with self.assertRaises(ValueError):
            shot_framing.validate({"mode": "still_fx", "camera_hold": True, "camera_move": move})

    def test_region_hides_changes_from_an_effect_that_ignores_its_roi(self):
        import numpy as np

        class GlobalEffect:
            def apply_frame(self, effect, frame, ctx, params):
                frame[:] = 100
                return frame

        frame = np.zeros((16, 16, 3), dtype=np.uint8)
        region = {"roi": [.25, .25, .75, .75], "opacity": .5}
        out = shot_framing.region_apply(GlobalEffect(), "example", frame, None, region)
        self.assertTrue((out[4:12, 4:12] == 50).all())
        self.assertEqual(int(out.sum()), 8 * 8 * 3 * 50)
