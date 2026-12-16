import importlib.machinery
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

PACKAGE = Path(__file__).resolve().parents[1] / 'packages' / 'gnome-control-center'


class ClickLevelTests(unittest.TestCase):
    def setUp(self):
        loader = importlib.machinery.SourceFileLoader('click', str(PACKAGE / 'aurora-trackpad-click'))
        self.click = importlib.util.module_from_spec(importlib.util.spec_from_loader('click', loader))
        loader.exec_module(self.click)
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        root = Path(sandbox.name)
        self.click.DRIVERS = root / 'drivers'
        self.click.PARAMS = root / 'params'
        self.click.STATE = root / 'state'
        self.click.LEVEL = self.click.PARAMS / 'haptic_click_level'
        self.click.PARAMS.mkdir()
        self.click.STATE.mkdir()
        self.host = self.click.PARAMS / 'haptic_press'
        self.host.write_text('Y\n')
        self.click.LEVEL.write_text('medium\n')
        for driver, node in [('magicmouse', 'pad:1'), ('hid-apple-mtp-haptic', 'actuator:1')]:
            path = root / 'transport' / node
            path.mkdir(parents=True)
            link = self.click.DRIVERS / driver / node
            link.parent.mkdir(parents=True)
            link.symlink_to(path)
        self.actuator = link
        self.caps = root / 'transport/pad:1/input/input4/capabilities'
        self.caps.mkdir(parents=True)
        (self.caps / 'abs').write_text('400000000000000\n')
        (self.caps / 'ff').write_text('8000 0\n')

    def test_read_has_no_side_effects_and_presets_round_trip(self):
        self.assertEqual(self.click.current(), 'medium')
        self.assertFalse(list(self.click.STATE.iterdir()))
        for level in ['firm', 'light', 'medium']:
            self.click.apply(level)
            self.assertEqual(self.click.current(), level)
            self.assertEqual((self.click.STATE / 'level').read_text(),
                             f'.AURORA_CLICK_LEVEL={level}\n')

    def test_unsupported_devices_and_firmware_ownership(self):
        for path in [self.host, self.caps / 'abs', self.caps / 'ff']:
            previous = path.read_text()
            path.write_text('0\n')
            with self.assertRaises(OSError):
                self.click.apply('firm')
            path.write_text(previous)
        self.actuator.unlink()
        self.actuator.symlink_to(self.click.STATE)
        with self.assertRaises(OSError):
            self.click.apply('firm')
        self.assertEqual(self.click.LEVEL.read_text(), 'medium\n')
        self.assertFalse(list(self.click.STATE.iterdir()))

    def test_reject_other_values_and_old_kernels(self):
        for value in ['', '1', 'Firm', 'firm\n', 'light\nOTHER=1']:
            with self.assertRaises(ValueError):
                self.click.apply(value)
        self.click.LEVEL.unlink()
        with self.assertRaises(OSError):
            self.click.apply('light')
        self.assertFalse(self.click.LEVEL.exists())
        self.assertFalse(list(self.click.STATE.iterdir()))

    def test_failed_readback_or_save_preserves_both_settings(self):
        self.click.apply('light')
        for failure in (patch.object(self.click, 'current', side_effect=['light', 'medium']),
                        patch.object(self.click.os, 'replace', side_effect=OSError)):
            with failure, self.assertRaises(OSError):
                self.click.apply('firm')
            self.assertEqual(self.click.current(), 'light')
            self.assertEqual(list(self.click.STATE.iterdir()), [self.click.STATE / 'level'])
            self.assertEqual((self.click.STATE / 'level').read_text(), '.AURORA_CLICK_LEVEL=light\n')
