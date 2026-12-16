"""Verify Mesa specs select canonical aurora/asahi driver options and asahi_clc paths."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPECS = [
    ROOT / "packages/mesa-aurora/mesa-aurora.spec",
    ROOT / "packages/mesa-aurora/f45/mesa-aurora.spec",
    ROOT / "packages/mesa-aurora-fex-guest/mesa-aurora-fex-guest.spec",
    ROOT / "packages/mesa-aurora-fex-guest/f45/mesa-aurora-fex-guest.spec",
]


class MesaClcPathTests(unittest.TestCase):
    def test_specs_support_both_asahi_and_aurora_clc_layouts(self):
        for spec in SPECS:
            with self.subTest(spec=spec.relative_to(ROOT).as_posix()):
                text = spec.read_text()
                self.assertIn("if [ -d src/aurora/clc ]; then", text)
                self.assertIn("agx_driver=aurora", text)
                self.assertIn("agx_driver=asahi", text)
                self.assertIn("asahi_clc=src/aurora/clc/asahi_clc", text)
                self.assertIn("asahi_clc=src/asahi/clc/asahi_clc", text)
                self.assertIn("-Dgallium-drivers=${agx_driver},", text)
                self.assertIn("-Dvulkan-drivers=${agx_driver},", text)
                self.assertNotIn("-Dgallium-drivers=asahi", text)
                self.assertNotIn("-Dvulkan-drivers=asahi", text)
                self.assertIn('"$asahi_clc"', text)
                self.assertIn("$PWD/tools/$asahi_clc", text)
                self.assertNotIn("tools/src/asahi/clc/asahi_clc", text)

    def test_shell_selector_under_strict_mode(self):
        script = (
            "set -euo pipefail; "
            "if [ -d src/aurora/clc ]; then agx_driver=aurora; asahi_clc=src/aurora/clc/asahi_clc; "
            "else agx_driver=asahi; asahi_clc=src/asahi/clc/asahi_clc; fi; "
            'printf "%s:%s" "$agx_driver" "$asahi_clc"'
        )
        for subdir, expected in [
            ("src/asahi/clc", "asahi:src/asahi/clc/asahi_clc"),
            ("src/aurora/clc", "aurora:src/aurora/clc/asahi_clc"),
        ]:
            with self.subTest(layout=subdir), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / subdir).mkdir(parents=True)
                out = subprocess.check_output(["bash", "-c", script], cwd=tmp, text=True)
                self.assertEqual(out, expected)


if __name__ == "__main__":
    unittest.main()
