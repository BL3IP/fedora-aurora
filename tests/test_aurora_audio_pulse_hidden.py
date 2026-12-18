import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONF = ROOT / "packages" / "aurora-audio" / "65-pulse-hide-hidden-nodes.conf"
SPEC = ROOT / "packages" / "aurora-audio" / "aurora-audio.spec"


class AuroraAudioPulseHiddenConfTests(unittest.TestCase):
    def test_hides_node_hidden_for_unrestricted_pipewire_pulse_only(self):
        text = CONF.read_text()
        active = "\n".join(
            line for line in text.splitlines() if not line.lstrip().startswith("#")
        )
        self.assertIn("access.permission-managers = [", active)
        self.assertIn('name = "pulse-hide-hidden-nodes"', active)
        self.assertIn('default_permissions = "all"', active)
        self.assertIn('node.hidden = "true"', active)
        self.assertIn('set-permissions = "-"', active)

        self.assertIn("access.rules = [", active)
        self.assertIn('client.api = "pipewire-pulse"', active)
        # Must restrict to unrestricted clients so Flatpak/Portal/Snap/restricted
        # clients continue through WirePlumber's sandbox access hooks unchanged.
        self.assertIn('access = "unrestricted"', active)
        self.assertIn('permission_manager_name = "pulse-hide-hidden-nodes"', active)

    def test_spec_installs_conf_in_wireplumber_conf_d(self):
        spec = SPEC.read_text()
        m = re.search(r"(?m)^Source(\d+):\s*65-pulse-hide-hidden-nodes\.conf\s*$", spec)
        self.assertIsNotNone(m, "SourceN for 65-pulse-hide-hidden-nodes.conf missing")
        src_num = m.group(1)
        self.assertIn(
            f"install -Dm644 %{{SOURCE{src_num}}} "
            "%{buildroot}%{_datadir}/wireplumber/wireplumber.conf.d/65-pulse-hide-hidden-nodes.conf",
            spec,
        )


if __name__ == "__main__":
    unittest.main()
