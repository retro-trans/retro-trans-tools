import os
import faulthandler
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from retro_trans import diagnostics, mx_bgm, bgm_audio, z2_bgm
from retro_trans.gui import Application
from test_mx_bgm import fixture, audio


class BgmGuiTests(unittest.TestCase):
    def setUp(self):
        faulthandler.dump_traceback_later(90, exit=True)
        self.addCleanup(faulthandler.cancel_dump_traceback_later)
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.environment = patch.dict(os.environ, {'RETRO_TRANS_DATA_DIR': str(self.root/'settings')})
        self.environment.start()
        self.warning_patch = patch('retro_trans.mx_bgm_ui.messagebox.askokcancel', return_value=True)
        self.warning = self.warning_patch.start()
        self.addCleanup(self.warning_patch.stop)
        # Exercise a mapped native window, as the main GUI suite does. Aqua
        # must not wait for visibility while a withdrawn notebook is changed.
        self.app = Application(startup=False)
        self.app.attributes('-alpha', 0)
        for callback in self.app.tk.splitlist(self.app.tk.call('after', 'info')):
            self.app.after_cancel(callback)
        self.app.notebook.select(6)
        self.app.update()
        self.ui = self.app.bgm
        self.source = self.root/'english.iso'; fixture(self.source, shifted=True)
        self.replacement = self.root/'tone.at3'; self.replacement.write_bytes(audio(blocks=4))

    def tearDown(self):
        self.app.cancel.set()
        for thread in self.app.threads:
            thread.join(timeout=10)
        self.app.destroy()
        diagnostics.close_session()
        self.environment.stop()
        self.temp.cleanup()

    def finish(self):
        until = time.monotonic()+10
        while self.app.busy and time.monotonic() < until:
            self.app.update(); self.app.poll(); time.sleep(.01)
        self.assertFalse(self.app.busy)

    def load(self):
        self.ui.source.set(str(self.source)); self.ui.load(); self.finish()
        self.assertIsNotNone(self.ui.image, self.app.detail.get())

    def test_browse_lists_tracks_and_actual_worker_creates_verified_copy(self):
        with patch('retro_trans.mx_bgm_ui.filedialog.askopenfilename', return_value=str(self.source)):
            self.ui.browse(self.ui.source, '.iso', False)
        self.finish()
        self.assertEqual(self.ui.track().id, 81)
        self.assertEqual(len(self.ui.tracks['values']), 79)
        self.assertEqual(str(self.app.apply_button['state']), 'disabled')
        self.ui.audio.set(str(self.replacement)); self.ui.loop.set('Whole track')
        self.assertEqual(str(self.app.apply_button['state']), 'normal')
        self.app.apply()
        self.assertTrue(self.app.busy)
        self.assertEqual(str(self.ui.extract_button['state']), 'disabled')
        self.finish()
        self.assertEqual(self.app.status.get(), 'Completed.', self.app.detail.get())
        output = Path(self.ui.output.get())
        self.assertTrue(output.is_file())
        self.assertEqual(mx_bgm.inspect(output).track(81).audio.loop, (0, 3072))
        self.assertEqual(mx_bgm.inspect(self.source).track(81).audio.loop, None)

    def test_z2_worker_lists_limit_warns_and_replaces_without_catalog(self):
        from test_z2_bgm import fixture as z2_fixture, plus_audio
        profile, _, _ = z2_fixture(self.source)
        self.replacement.write_bytes(plus_audio(blocks=4))
        with patch.dict(z2_bgm.PROFILES, {'ULJS00379': profile}):
            self.load()
            self.assertIn('Converted audio:', self.ui.summary.get())
            self.assertEqual(len(self.ui.tracks['values']), 3)
            self.ui.audio.set(str(self.replacement))
            output = self.root/'z2-custom.iso'; self.ui.output.set(str(output))
            self.app.apply(); self.finish()
            self.assertEqual(self.app.status.get(), 'Completed.', self.app.detail.get())
            self.assertEqual(z2_bgm.inspect(output).track(1).audio.loop, (0, 4096))
        warning = self.warning.call_args.args[1]
        self.assertIn(mx_bgm.UPDATE_WARNING, warning)
        self.assertIn('Keep your saved games', warning)

    def test_extract_and_stale_selection_are_independent_of_catalog(self):
        self.load()
        target = self.root/'track.at3'
        with patch('retro_trans.mx_bgm_ui.filedialog.asksaveasfilename', return_value=str(target)):
            self.ui.extract(); self.finish()
        self.assertEqual(target.read_bytes(), audio())
        old = self.ui.image
        self.ui.source.set(str(self.root/'another.iso'))
        self.ui.loaded(old)
        self.assertIsNone(self.ui.image)
        self.assertEqual(str(self.ui.extract_button['state']), 'disabled')
        self.assertEqual(str(self.app.apply_button['state']), 'disabled')

    def test_update_warning_precedes_work_and_cancel_leaves_files_untouched(self):
        self.load()
        original = self.source.read_bytes()
        output = self.root/'custom.iso'
        self.ui.audio.set(str(self.replacement)); self.ui.output.set(str(output))
        self.warning.return_value = False
        with patch.object(self.app, 'start') as start:
            self.app.apply()
            start.assert_not_called()
        self.warning.assert_called_once()
        self.assertIn(mx_bgm.UPDATE_WARNING, self.warning.call_args.args[1])
        self.assertEqual(self.warning.call_args.kwargs['default'], 'cancel')
        self.assertFalse(output.exists())
        self.assertEqual(self.source.read_bytes(), original)
        self.assertFalse(self.app.busy)

    def test_invalid_custom_loop_is_reported_without_output(self):
        self.load()
        self.ui.audio.set(str(self.replacement)); self.ui.output.set(str(self.root/'custom.iso'))
        self.ui.loop.set('Custom seconds'); self.ui.start.set('NaN'); self.ui.end.set('2')
        self.app.apply(); self.finish()
        self.assertIn('loop start/end', self.app.detail.get())
        self.assertFalse(Path(self.ui.output.get()).exists())

    @unittest.skipUnless((bgm_audio.native_root()/'manifest.json').is_file(), 'Build audio tools first')
    def test_mp3_browse_and_background_conversion(self):
        self.load()
        music = Path(__file__).parent/'fixtures/bgm-audio/tone.mp3'
        with patch('retro_trans.mx_bgm_ui.filedialog.askopenfilename', return_value=str(music)):
            self.ui.browse(self.ui.audio, '.at3', False)
        self.assertEqual(self.ui.loop.get(), 'Whole track')
        output = self.root/'converted.iso'
        self.ui.output.set(str(output)); self.app.apply()
        self.assertTrue(self.app.busy)
        self.app.update()
        self.finish()
        self.assertEqual(self.app.status.get(), 'Completed.', self.app.detail.get())
        self.assertIsNotNone(mx_bgm.inspect(output).track(81).audio.loop)
