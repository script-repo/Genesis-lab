import re
import unittest
from pathlib import Path


def luminance(code):
    rgb = [v / 255 for v in bytes.fromhex(code)]
    linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb]
    return sum(v * w for v, w in zip(linear, (0.2126, 0.7152, 0.0722)))


class Palette(unittest.TestCase):
    def test_contrast(self):
        css = (Path(__file__).resolve().parents[1] / "ui/theme.css").read_text()
        colors = dict(re.findall(r"--(\w+): #([\da-fA-F]{6});", css))
        for surface in ("canvas", "panel", "selected"):
            for ink in [
                "text",
                "muted",
                "accent",
                "comparison",
                "success",
                "error",
                "control",
                "hover",
                "pressed",
            ]:
                with self.subTest(surface=surface, ink=ink):
                    ratio = (luminance(colors[ink]) + 0.05) / (
                        luminance(colors[surface]) + 0.05
                    )
                    self.assertGreaterEqual(ratio, 3 if ink == "control" else 4.5)
