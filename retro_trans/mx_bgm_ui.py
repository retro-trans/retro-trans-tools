"""Compact MX music controls sharing the application's worker and progress UI."""
from decimal import Decimal, InvalidOperation
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import mx_bgm, mx_ps2_bgm, srw_z_bgm, z2_bgm, game_bgm
from .bgm_audio import FORMATS
from .core import PatchError


class BgmTab:
    def __init__(self, app, page):
        self.app, self.image = app, None
        self.source, self.audio, self.output, self.choice = (tk.StringVar(app) for _ in range(4))
        self.summary = tk.StringVar(app, value='PSP: MX Portable, Z2 Hakai / Saisei • PS2: MX, Z')
        self.loop = tk.StringVar(app, value='Whole track')
        self.start = tk.StringVar(app, value='0')
        self.end = tk.StringVar(app)
        self.row(page, 0, 'Source ISO:', self.source, '.iso')
        ttk.Label(page, text='Track:').grid(row=1, column=0, sticky='w')
        self.tracks = ttk.Combobox(page, textvariable=self.choice, state='readonly', width=1)
        self.tracks.grid(row=1, column=1, sticky='ew', pady=3)
        app.controls.append(self.tracks); app.readonly_controls.append(self.tracks)
        self.load_button = app.button(page, 'Load tracks', self.load)
        self.load_button.grid(row=1, column=2, sticky='ew', padx=(8, 0))
        ttk.Label(page, textvariable=self.summary, style='Muted.TLabel', wraplength=460).grid(
            row=2, column=0, columnspan=2, sticky='ew', pady=4)
        self.extract_button = app.button(page, 'Extract…', self.extract)
        self.extract_button.grid(row=2, column=2, sticky='ew', padx=(8, 0))
        self.row(page, 3, 'Music file:', self.audio, '.at3')
        ttk.Label(page, text='Loop:').grid(row=4, column=0, sticky='w')
        loops = ttk.Frame(page)
        loops.grid(row=4, column=1, sticky='ew', pady=3)
        loops.columnconfigure(0, weight=1)
        box = ttk.Combobox(loops, textvariable=self.loop, state='readonly', width=15,
                          values=['Keep file loop', 'No loop', 'Whole track', 'Custom seconds'])
        box.grid(row=0, column=0, sticky='ew')
        app.controls.append(box); app.readonly_controls.append(box)
        self.loop_fields = []
        for column, label, variable in ((1, 'From', self.start), (3, 'to', self.end)):
            ttk.Label(loops, text=label).grid(row=0, column=column, padx=4)
            entry = ttk.Entry(loops, textvariable=variable, width=7)
            entry.grid(row=0, column=column+1)
            app.controls.append(entry); self.loop_fields.append(entry)
        app.button(page, 'Instructions', self.instructions).grid(
            row=4, column=2, sticky='ew', padx=(8, 0))
        self.row(page, 5, 'New ISO copy:', self.output, '.iso', save=True)
        ttk.Label(page, text='Custom-music ISOs cannot receive translation updates. Keep a clean ISO; update it, then reapply music.',
                  style='Muted.TLabel', wraplength=620).grid(row=6, column=0, columnspan=3, sticky='ew', pady=5)
        self.source.trace_add('write', self.invalidate)
        self.choice.trace_add('write', self.track_changed)
        for variable in (self.audio, self.output, self.loop, self.start, self.end):
            variable.trace_add('write', lambda *args: app.update_action())

    def row(self, page, row, label, variable, extension, save=False):
        ttk.Label(page, text=label).grid(row=row, column=0, sticky='w', padx=(0, 8), pady=3)
        entry = ttk.Entry(page, textvariable=variable, width=1)
        entry.grid(row=row, column=1, sticky='ew', pady=3)
        self.app.controls.append(entry)
        self.app.button(page, 'Save as…' if save else 'Browse…',
                        lambda: self.browse(variable, extension, save)).grid(row=row, column=2, sticky='ew', padx=(8, 0))

    def browse(self, variable, extension, save):
        options = dict(parent=self.app, filetypes=[('Game ISO', '*.iso')] if extension == '.iso' else
                       [('Audio / video', FORMATS), ('All files', '*.*')])
        if save:
            path = filedialog.asksaveasfilename(confirmoverwrite=False, defaultextension=extension,
                                                initialfile=Path(variable.get()).name, **options)
        else:
            path = filedialog.askopenfilename(**options)
        if path:
            variable.set(path)
            if variable is self.source:
                candidate = Path(path).with_name(Path(path).stem+'-custom-bgm.iso')
                index = 2
                while candidate.exists():
                    candidate = Path(path).with_name(Path(path).stem+'-custom-bgm-'+str(index)+'.iso')
                    index += 1
                self.output.set(str(candidate))
                self.load()

    def invalidate(self, *args):
        self.image = None
        self.tracks.configure(values=[])
        self.choice.set('')
        self.summary.set('Load tracks from this ISO.')
        self.app.update_action()

    def track(self):
        if self.image:
            return next((t for t in self.image.tracks if t.label == self.choice.get()), None)

    def track_changed(self, *args):
        track = self.track()
        if track and self.is_ps2():
            self.summary.set('{} • {} • Experimental PS2 playback\n44,100 Hz mono • Streamed songs up to 30 minutes'.format(self.game_name(), self.image.edition))
        elif track:
            self.summary.set('{:.1f} seconds • 44,100 Hz stereo • {}-byte blocks\nMaximum replacement: {:,} bytes'.format(
                track.audio.samples/track.audio.rate, track.audio.alignment, track.slot_bytes))
            if isinstance(self.image, z2_bgm.Image):
                seconds = max(0, ((track.slot_bytes-184)//2048*2048-4464)/44100)
                self.summary.set('{} • Original: {:.1f}s\nConverted audio: up to {:.1f}s; prepared ATRAC3plus: {:,} bytes'.format(
                    self.image.name, track.audio.samples/track.audio.rate, seconds, track.slot_bytes))
        self.app.update_action()

    def is_ps2(self):
        return isinstance(self.image, (srw_z_bgm.Image, mx_ps2_bgm.Image))

    def game_name(self):
        if isinstance(self.image, z2_bgm.Image):
            return self.image.name
        return 'SRW MX' if isinstance(self.image, mx_ps2_bgm.Image) else 'SRW Z'

    def update(self):
        available = not self.app.busy and self.track() is not None
        self.load_button.configure(state='normal' if not self.app.busy and self.source.get().strip() else 'disabled')
        self.extract_button.configure(state='normal' if available else 'disabled')
        for entry in self.loop_fields:
            entry.configure(state='normal' if not self.app.busy and self.loop.get() == 'Custom seconds' else 'disabled')
        return available and bool(self.audio.get().strip() and self.output.get().strip())

    def load(self):
        if self.app.busy or not self.source.get().strip():
            return
        source = self.source.get().strip()
        self.invalidate()
        self.app.start(lambda cancel, progress: game_bgm.inspect(source, cancel, progress), 'bgm_scan')

    def loaded(self, image):
        if self.app.cancel.is_set() or image.path != Path(self.source.get().strip()).absolute():
            return
        self.image = image
        self.tracks.configure(values=[t.label for t in image.tracks])
        ps2 = self.is_ps2()
        default = z2_bgm.TITLE_TRACKS[image.disc_id] if isinstance(image, z2_bgm.Image) else (50 if isinstance(image, mx_ps2_bgm.Image) else (0 if ps2 else 81))
        self.choice.set((image.track(default) or image.tracks[0]).label)
        self.app.status.set('{} music tracks found. Choose a track to extract or replace.'.format(len(image.tracks)))
        self.app.detail.set('WAV, MP3, FLAC, M4A and other audio convert automatically. '
                            'The encoded music must fit the track. Your source ISO stays unchanged.')
        if ps2:
            self.app.detail.set('One replacement per clean ISO. '
                                'Music converts to mono; keep your clean ISO for updates. Physical PS2 testing is pending.')
        elif isinstance(image, z2_bgm.Image):
            self.app.detail.set('Audio converts to ATRAC3plus within the shown limit. '
                                'The game may disable loops for one-shot cues. Your source ISO stays unchanged.')
        self.app.progress.configure(value=100)
        self.app.update_action()

    def extract(self):
        track = self.track()
        if self.app.busy or track is None:
            return
        ps2 = self.is_ps2()
        path = filedialog.asksaveasfilename(parent=self.app, title='Extract original music bank' if ps2 else 'Extract ATRAC music', confirmoverwrite=False,
            defaultextension='.zip' if ps2 else '.at3',
            initialfile=((self.game_name().replace(' ', '-')+'-Track-{}.zip') if ps2 else
                         ((self.game_name().replace(' ', '-') if isinstance(self.image, z2_bgm.Image) else 'MX')+'-Track-{}.at3')).format(track.id),
            filetypes=[('Sequence and instrument bank', '*.zip')] if ps2 else [('ATRAC RIFF', '*.at3')])
        if path:
            image = self.image
            def work(cancel, progress):
                output = game_bgm.backend(image).extract(image.path, track.id, path, expected=image, cancel=cancel, progress=progress)
                return output, 'Extracted Track {} without changing the ISO.'.format(track.id)
            self.app.start(work, 'bgm_extract')

    def apply(self):
        if not self.update():
            return
        ps2 = self.is_ps2()
        extra = ('\n\n'+self.game_name()+' uses an experimental playback adapter and 44,100 Hz mono audio. '
                 'One replacement per clean ISO. Physical PS2 testing is pending.') if ps2 else ''
        if isinstance(self.image, z2_bgm.Image):
            extra = ('\n\nExisting PSP game-data installations may contain the old music. '
                     'Use the new ISO without installed game data, or reinstall that game data from it. '
                     'Keep your saved games. Physical PSP playback is untested.')
        if not messagebox.askokcancel('Keep a clean ISO for updates',
                mx_bgm.UPDATE_WARNING+extra+'\n\nCreate the custom-music copy?',
                icon='warning', default='cancel', parent=self.app):
            return
        image, track = self.image, self.track()
        source, destination = self.audio.get().strip(), self.output.get().strip()
        mode = {'Keep file loop': 'keep', 'No loop': 'none', 'Whole track': 'whole', 'Custom seconds': 'custom'}[self.loop.get()]
        start, end = self.start.get(), self.end.get()
        def work(cancel, progress):
            first = last = None
            if mode == 'custom':
                try:
                    a, b = Decimal(start), Decimal(end)
                    if not a.is_finite() or not b.is_finite() or not 0 <= a < b <= 86400:
                        raise ValueError()
                    rate = 44100 if ps2 else track.audio.rate
                    first, last = round(a*rate), round(b*rate)
                except (InvalidOperation, ValueError):
                    raise PatchError('Enter valid loop start/end times in seconds.') from None
            result = game_bgm.backend(image).replace(image.path, track.id, source, destination, expected=image, loop=mode,
                                    loop_start=first, loop_end=last, cancel=cancel, progress=progress)
            return result['output'], ('Track {} replaced. The complete ISO was verified; translation, artwork and voices are unchanged.\n'
                                      +mx_bgm.UPDATE_WARNING).format(track.id)
        self.app.start(work, 'bgm_replace')

    def instructions(self):
        guide = game_bgm.backend(self.image).GUIDE if self.image else mx_bgm.GUIDE+'\n\n'+mx_ps2_bgm.GUIDE+'\n\n'+srw_z_bgm.GUIDE+'\n\n'+z2_bgm.GUIDE
        messagebox.showinfo('Custom game music', guide, parent=self.app)
