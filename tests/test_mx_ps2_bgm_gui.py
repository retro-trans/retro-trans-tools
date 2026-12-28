import unittest
from unittest.mock import patch

import test_mx_bgm_gui as mx_gui
from test_mx_ps2_bgm import fixture
from retro_trans import mx_ps2_bgm, mx_ps2_stream


class MXPS2GuiTests(unittest.TestCase):
    tearDown = mx_gui.BgmGuiTests.tearDown
    finish = mx_gui.BgmGuiTests.finish
    load = mx_gui.BgmGuiTests.load

    def setUp(self):
        mx_gui.BgmGuiTests.setUp(self)
        deps = fixture(self.source)
        for p in (patch.dict(mx_ps2_bgm.DEPENDENCIES, deps),
                  patch.object(mx_ps2_stream, 'DRIVER_SHA256', deps[mx_ps2_bgm.MODULE])):
            p.start(); self.addCleanup(p.stop)

    def test_automatic_mx_detection_default_track_and_warning(self):
        self.load()
        self.assertIsInstance(self.ui.image, mx_ps2_bgm.Image)
        self.assertEqual(len(self.ui.tracks['values']), 86)
        self.assertEqual(self.ui.track().id, 50)
        self.assertIn('SRW MX', self.ui.summary.get())
        self.ui.audio.set(str(self.replacement)); self.ui.output.set(str(self.root/'out.iso'))
        self.warning.return_value = False
        with patch.object(self.app, 'start') as work:
            self.ui.apply(); work.assert_not_called()
        self.assertIn('SRW MX', self.warning.call_args.args[1])
        self.assertIn('translation updates', self.warning.call_args.args[1])

    def test_extract_and_custom_loop_use_mx_backend(self):
        self.load()
        out = self.root/'track.zip'
        with patch('retro_trans.mx_bgm_ui.filedialog.asksaveasfilename', return_value=str(out)) as dialog:
            self.ui.extract(); self.finish()
        self.assertEqual(dialog.call_args.kwargs['initialfile'], 'SRW-MX-Track-50.zip')
        self.assertTrue(out.is_file())
        self.ui.audio.set(str(self.replacement)); self.ui.output.set(str(self.root/'custom.iso'))
        self.ui.loop.set('Custom seconds'); self.ui.start.set('2'); self.ui.end.set('10')
        with patch.object(mx_ps2_bgm, 'replace', return_value={'output': self.root/'custom.iso'}) as replace:
            self.ui.apply(); self.finish()
        self.assertEqual(replace.call_args.kwargs['loop_start'], 88200)
        self.assertEqual(replace.call_args.kwargs['loop_end'], 441000)
