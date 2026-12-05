import unittest
from unittest.mock import patch

import test_mx_bgm_gui as mx_gui
from test_srw_z_bgm import fixture
from retro_trans import srw_z_bgm


class ZGuiTests(unittest.TestCase):
    tearDown = mx_gui.BgmGuiTests.tearDown
    finish = mx_gui.BgmGuiTests.finish
    load = mx_gui.BgmGuiTests.load

    def setUp(self):
        mx_gui.BgmGuiTests.setUp(self)
        digest, _ = fixture(self.source)
        p = patch.object(srw_z_bgm, 'MODULE_SHA256', digest)
        p.start(); self.addCleanup(p.stop)

    def test_load_auto_dispatch_default_and_warning_cancel(self):
        self.load()
        self.assertIsInstance(self.ui.image, srw_z_bgm.Image)
        self.assertEqual(len(self.ui.tracks['values']), 101)
        self.assertEqual(self.ui.track().id, 0)
        self.assertIn('mono', self.ui.summary.get())
        self.ui.audio.set(str(self.replacement)); self.ui.output.set(str(self.root/'out.iso'))
        self.warning.return_value = False
        with patch.object(self.app, 'start') as work:
            self.ui.apply(); work.assert_not_called()
        self.assertIn('experimental', self.warning.call_args.args[1])
        self.assertIn('One replacement', self.warning.call_args.args[1])

    def test_invalid_mx_ps2_load_explains_missing_file_and_disables_replacement(self):
        fixture(self.source, 'SLPS_253.45')
        self.ui.source.set(str(self.source))
        self.ui.load(); self.finish()
        self.assertIsNone(self.ui.image)
        self.assertIn('Overlapping ISO', self.app.status.get())
        self.assertIn('Overlapping ISO', self.app.detail.get())
        self.assertFalse(self.ui.tracks['values'])
        self.assertEqual(str(self.app.apply_button['state']), 'disabled')
        self.assertEqual(str(self.ui.extract_button['state']), 'disabled')

    def test_custom_seconds_and_extract_are_dispatched_to_ps2(self):
        self.load()
        self.ui.audio.set(str(self.replacement)); self.ui.output.set(str(self.root/'out.iso'))
        self.ui.loop.set('Custom seconds'); self.ui.start.set('1.5'); self.ui.end.set('5')
        with patch.object(srw_z_bgm, 'replace', return_value={'output': self.root/'out.iso'}) as replace:
            self.ui.apply(); self.finish()
        self.assertEqual(replace.call_args.kwargs['loop_start'], 66150)
        self.assertEqual(replace.call_args.kwargs['loop_end'], 220500)
        target = self.root/'bank.zip'
        with patch('retro_trans.mx_bgm_ui.filedialog.asksaveasfilename', return_value=str(target)) as dialog:
            self.ui.extract(); self.finish()
        self.assertEqual(dialog.call_args.kwargs['defaultextension'], '.zip')
        self.assertTrue(target.is_file())
