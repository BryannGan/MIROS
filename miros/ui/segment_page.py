"""
The Segment step of `miros gui`: a CT/MR volume shown as three slices in
the 3D view, seeds placed by clicking on the slices, the pretrained model
chosen (and downloaded) here, and SeqSeg run in the background.

Seeds are what SeqSeg needs: a start point, a second point a little
further along the vessel (the direction), and the lumen radius there.
Two clicks place a seed; the radius comes from the spin box.
"""
import threading
from pathlib import Path
from typing import List, Optional

import numpy as np


class SegmentPage:
    """Built by MainWindow; `widget` is the Qt page. Needs qtpy (checked by the window)."""

    def __init__(self, main):
        from qtpy import QtCore, QtWidgets
        self.main = main
        self.W = QtWidgets
        self.QtCore = QtCore
        self.image = None                 # pyvista ImageData in world coordinates
        self.image_path: Optional[Path] = None
        self.dicom = None                 # (io.image.Series, SimpleITK image) when the image is a DICOM series
        self.seeds: List[dict] = []
        self.pending = None               # first click of a seed, waiting for the direction click
        self._download_thread = None

        page = QtWidgets.QWidget()
        self.widget = page
        lay = QtWidgets.QVBoxLayout(page)
        head = QtWidgets.QLabel('<b>Start from an image</b> — SeqSeg traces the vessel tree from seeds; '
                                'MIROS opens the outlets and continues from there.')
        head.setWordWrap(True)                # a label that cannot wrap sets the window's minimum width
        lay.addWidget(head)
        demo = QtWidgets.QHBoxLayout()
        self.demo_btn = QtWidgets.QPushButton('Run the demo scan')
        self.demo_btn.setToolTip('An MR angiogram of the abdominal aorta with its seed, a typical resting inflow and '
                                 '120/80 mmHg targets already set (14 MB, downloaded once), run from segmentation '
                                 'to the report: minutes with a GPU, longer without.')
        self.demo_btn.clicked.connect(lambda *_: self.try_demo())
        demo.addWidget(self.demo_btn)
        hint = QtWidgets.QLabel('no scan at hand? one click runs this one from image to results')
        hint.setStyleSheet('color: gray'); hint.setWordWrap(True)
        demo.addWidget(hint, 1)
        lay.addLayout(demo)
        form = QtWidgets.QFormLayout()
        self.image_edit = QtWidgets.QLineEdit()
        self.image_edit.setPlaceholderText('a volume file or a DICOM folder')
        self.image_edit.editingFinished.connect(self._image_path_typed)
        b = QtWidgets.QPushButton('File…'); b.clicked.connect(self._browse_image)
        bd = QtWidgets.QPushButton('DICOM folder…'); bd.clicked.connect(self._browse_dicom)
        r = QtWidgets.QHBoxLayout(); r.addWidget(self.image_edit); r.addWidget(b); r.addWidget(bd)
        form.addRow('image', r)
        self.units = QtWidgets.QComboBox(); self.units.addItems(['mm', 'cm'])
        self.units.currentTextChanged.connect(self._units_changed)
        self.units_hint = QtWidgets.QLabel(''); self.units_hint.setStyleSheet('color: gray')
        r2 = QtWidgets.QHBoxLayout(); r2.addWidget(self.units); r2.addWidget(self.units_hint); r2.addStretch()
        form.addRow('image units', r2)
        self.model = QtWidgets.QComboBox()
        from ..models import MODELS
        for k, m in MODELS.items():
            self.model.addItem('%s — %s' % (k, m['description']), k)
        self.model_status = QtWidgets.QLabel('')
        self.download_btn = QtWidgets.QPushButton('Download'); self.download_btn.clicked.connect(self._download)
        r3 = QtWidgets.QHBoxLayout(); r3.addWidget(self.model, 1); r3.addWidget(self.model_status); r3.addWidget(self.download_btn)
        form.addRow('model', r3)
        self.model.currentIndexChanged.connect(lambda *_: (self._model_status(), self._fill_tracing_configs()))
        self.tracing = QtWidgets.QComboBox()
        self.tracing.setToolTip('The tracing settings SeqSeg uses. The one that suits the chosen model is '
                                'picked for you; press "all settings…" to see and change every one of them.')
        self.steps = QtWidgets.QSpinBox(); self.steps.setRange(10, 100000); self.steps.setValue(1000)
        self.steps.setToolTip('Total tracing steps. One step walks about one vessel radius, so this is how far '
                              'the tracing gets in all, and it sets most of the run time.')
        self.branches = QtWidgets.QSpinBox(); self.branches.setRange(1, 1000); self.branches.setValue(100)
        self.branches.setToolTip('How many branches SeqSeg may start. Stop it wandering into every small '
                                 'vessel by keeping this near the number of outlets you want to model.')
        self.steps_branch = QtWidgets.QSpinBox(); self.steps_branch.setRange(1, 100000); self.steps_branch.setValue(100)
        self.steps_branch.setToolTip('How far it follows one branch before moving to the next. Low values '
                                     'spread the effort over the tree; high values chase one vessel to its end.')
        self.centerline_box = QtWidgets.QCheckBox('centerline the tree')
        self.centerline_box.setToolTip('Ask SeqSeg for a centerline of the whole tree. The vessel ends then come '
                                       'from it, which is more reliable than reading them off the surface. '
                                       'Costs about half a minute.')
        self.centerline_box.setChecked(True)
        self.edit_cfg = QtWidgets.QPushButton('all settings…')
        self.edit_cfg.setToolTip('Open the whole tracing config: every SeqSeg setting, saved as a copy in the case')
        self.edit_cfg.clicked.connect(self.edit_config)
        r5 = QtWidgets.QHBoxLayout()
        r5.addWidget(self.tracing, 1); r5.addWidget(self.centerline_box); r5.addWidget(self.edit_cfg)
        form.addRow('tracing config', r5)
        for label, wdg, hint in (('total steps', self.steps, 'aorta root to iliacs ≈ 800;  arch only ≈ 200'),
                                 ('branches', self.branches, 'aorta + arch vessels + renals ≈ 10'),
                                 ('steps per branch', self.steps_branch, 'a 10 cm vessel of 1 cm radius ≈ 20')):
            r = QtWidgets.QHBoxLayout()               # one row each: all on one line was 1700 px wide
            r.addWidget(wdg)
            h = QtWidgets.QLabel('(%s)' % hint); h.setStyleSheet('color: gray'); r.addWidget(h); r.addStretch()
            form.addRow(label, r)
        self.case_edit = QtWidgets.QLineEdit()
        b2 = QtWidgets.QPushButton('Browse…'); b2.clicked.connect(self._browse_case_dir)
        r4 = QtWidgets.QHBoxLayout(); r4.addWidget(self.case_edit); r4.addWidget(b2)
        form.addRow('case folder', r4)
        lay.addLayout(form)
        row = QtWidgets.QHBoxLayout()
        self.create_btn = QtWidgets.QPushButton('Create case from this image'); self.create_btn.clicked.connect(self.create_case)
        row.addWidget(self.create_btn); row.addStretch()
        lay.addLayout(row)

        seeds_head = QtWidgets.QLabel('<b>Seeds</b> — click a slice for the start point, then click again a '
                                      'centimetre or so further along the vessel to say which way to trace. '
                                      'Put the first seed where the inflow enters, for example the aortic root. '
                                      'Use the sliders in the 3D view to move the slices.')
        seeds_head.setWordWrap(True)
        lay.addWidget(seeds_head)
        srow = QtWidgets.QHBoxLayout()
        srow.addWidget(QtWidgets.QLabel('vessel radius at the seed'))
        self.radius = QtWidgets.QDoubleSpinBox(); self.radius.setRange(0.01, 1000); self.radius.setDecimals(2); self.radius.setValue(1.0)
        srow.addWidget(self.radius)
        self._units = self.units.currentText()
        self.radius_unit = QtWidgets.QLabel('[%s]' % self._units)
        srow.addWidget(self.radius_unit)
        srow.addStretch()
        self.pick_btn = QtWidgets.QPushButton('Add seed by clicking'); self.pick_btn.setCheckable(True)  # noqa: E501
        self.pick_btn.toggled.connect(self._toggle_pick)
        self.pick_btn.setEnabled(False)
        srow.addWidget(self.pick_btn)
        lay.addLayout(srow)
        radius_hint = QtWidgets.QLabel('The radius is in image coordinates, so it follows the image units above '
                                       '(an adult aorta ≈ 1.5 cm, a renal artery ≈ 0.25 cm).')
        radius_hint.setWordWrap(True); radius_hint.setStyleSheet('color: gray')
        lay.addWidget(radius_hint)
        self.seed_table = QtWidgets.QTableWidget(0, 4)
        self.seed_table.setHorizontalHeaderLabels(['point', 'direction', 'radius', ''])
        self.seed_table.verticalHeader().setVisible(False)
        self.seed_table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.seed_table)
        self.pick_hint = QtWidgets.QLabel(''); self.pick_hint.setStyleSheet('color: #9a6700')
        lay.addWidget(self.pick_hint)

        row2 = QtWidgets.QHBoxLayout()
        self.save_btn = QtWidgets.QPushButton('Save seeds'); self.save_btn.clicked.connect(self.save_seeds)
        self.run_btn = QtWidgets.QPushButton('▶ Segment and open outlets'); self.run_btn.clicked.connect(self.run_segment)
        row2.addStretch(); row2.addWidget(self.save_btn); row2.addWidget(self.run_btn)
        lay.addLayout(row2)
        self.message = QtWidgets.QLabel(''); self.message.setWordWrap(True)
        lay.addWidget(self.message)
        lay.addStretch()
        self._model_status()
        self._fill_tracing_configs()          # after the tracing widgets exist
        self._set_seeding_enabled(False)

    def _fill_tracing_configs(self):
        """The SeqSeg tracing configs on this machine, with the model's own first."""
        from ..models import MODELS
        from ..stages.segment import _seqseg_configs
        default = MODELS.get(self.model.currentData(), {}).get('config', '')
        names = sorted(_seqseg_configs())
        current = self.tracing.currentData()
        self.tracing.blockSignals(True)
        self.tracing.clear()
        self.tracing.addItem('%s (suits this model)' % default if default else 'default', '')
        for n in names:
            self.tracing.addItem(n, n)
        if current:
            i = self.tracing.findData(current)
            self.tracing.setCurrentIndex(max(i, 0))
        self.tracing.blockSignals(False)

    def edit_config(self):
        """Show the chosen tracing config, and save edits as a copy inside the case."""
        from ..models import MODELS
        from ..stages.segment import _seqseg_configs
        if self.main.case is None:
            return self.main.error('create the case first: the edited settings are saved inside it')
        own = self.main.case.dir / 'input' / 'seqseg_config.yaml'
        if own.exists():
            text, source = own.read_text(encoding='utf-8'), str(own)
        else:
            name = self.tracing.currentData() or MODELS.get(self.model.currentData(), {}).get('config', '')
            shipped = _seqseg_configs().get(name)
            if shipped is None:
                return self.main.error('cannot find the config %r that SeqSeg ships' % name)
            text, source = shipped.read_text(encoding='utf-8'), '%s (SeqSeg\'s own)' % name
        W = self.W
        dlg = W.QDialog(self.main.win)
        dlg.setWindowTitle('SeqSeg tracing settings')
        dlg.resize(760, 720)
        lay = W.QVBoxLayout(dlg)
        lay.addWidget(W.QLabel('From %s. Saving writes a copy to %s and points the case at it, so SeqSeg\'s '
                               'own configs stay untouched.' % (source, own)))
        editor = W.QPlainTextEdit(text)
        editor.setFont(self.main.QtGui.QFontDatabase.systemFont(self.main.QtGui.QFontDatabase.FixedFont))
        lay.addWidget(editor, 1)
        note = W.QLabel(''); note.setStyleSheet('color: #b3261e'); lay.addWidget(note)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Save | W.QDialogButtonBox.Cancel)
        lay.addWidget(buttons)
        buttons.rejected.connect(dlg.reject)

        def save():
            import yaml
            try:
                data = yaml.safe_load(editor.toPlainText())
            except Exception as e:                   # noqa: BLE001
                return note.setText('not valid YAML: %s' % e)
            if not isinstance(data, dict) or not data:
                return note.setText('the settings must be a mapping of NAME: value')
            own.parent.mkdir(parents=True, exist_ok=True)
            own.write_text(editor.toPlainText(), encoding='utf-8')
            from ..config_edit import set_values
            set_values(self.main.case.yaml, {'segmentation.config_name': 'input/seqseg_config.yaml'})
            self.main.refresh_status()
            self.message.setText('tracing settings saved to %s (%d settings)' % (own, len(data)))
            dlg.accept()
        buttons.accepted.connect(save)
        dlg.exec_()

    def _units_changed(self, unit: str):
        """Seeds live in image coordinates: convert what is already on screen to the new unit."""
        old = getattr(self, '_units', None)
        self._units = unit
        self.radius_unit.setText('[%s]' % unit)
        f = {('mm', 'cm'): 0.1, ('cm', 'mm'): 10.0}.get((old, unit))
        if f is None:
            return
        self.radius.setValue(self.radius.value() * f)
        for s in self.seeds:
            s['point'] = [v * f for v in s['point']]
            s['direction'] = [v * f for v in s['direction']]
            s['radius'] = s['radius'] * f
        self._refresh_seed_table()
        self.main.viewer.show_seeds(self.seeds)

    def _set_seeding_enabled(self, on: bool):
        """Seeds belong to a case, so they can only be placed once one exists."""
        for w in (self.pick_btn, self.save_btn, self.run_btn, self.radius, self.seed_table):
            w.setEnabled(on)
        if not on:
            self.pick_btn.setChecked(False)
        self.pick_hint.setText('' if on else 'Create the case from this image first, then place the seeds.')

    # ---- image ----------------------------------------------------------
    def _start_dir(self) -> str:
        here = self.image_edit.text().strip()
        if here:
            p = Path(here)
            return str(p if p.is_dir() else p.parent)
        return str(Path.home())

    def _browse_image(self):
        # Qt's own dialog, not the desktop one: the pattern list is then always applied
        # the same way, and a volume is never hidden by a portal's idea of the filter
        dlg = self.W.QFileDialog(self.main.win, 'Image volume', self._start_dir())
        dlg.setOption(self.W.QFileDialog.DontUseNativeDialog, True)
        dlg.setFileMode(self.W.QFileDialog.ExistingFile)
        dlg.setNameFilters(['Volumes (*.nii *.nii.gz *.mha *.mhd *.nrrd *.nhdr *.vti *.vtk *.vtk.gz)',
                            'All files (*)'])
        if dlg.exec_() and dlg.selectedFiles():
            f = dlg.selectedFiles()[0]
            self.image_edit.setText(f)
            self.load_image(Path(f))

    def _browse_dicom(self):
        dlg = self.W.QFileDialog(self.main.win, 'Folder with the DICOM images', self._start_dir())
        dlg.setOption(self.W.QFileDialog.DontUseNativeDialog, True)
        dlg.setFileMode(self.W.QFileDialog.Directory)
        dlg.setOption(self.W.QFileDialog.ShowDirsOnly, True)
        if dlg.exec_() and dlg.selectedFiles():
            self.open_dicom(Path(dlg.selectedFiles()[0]))

    def open_dicom(self, folder: Path, choose=None):
        """
        Find the series under `folder`; when there are several volumes (scout,
        phases, reformats), ask which one. `choose(labels) -> index` replaces
        the question, for tests.
        """
        from ..io.image import find_series, read_series
        self.main.status('looking for DICOM series in %s…' % folder)
        self.main._busy(True)
        try:
            volumes = [s for s in find_series(folder) if s.slices >= 3]
        finally:
            self.main._busy(False)
        if not volumes:
            return self.main.error('no DICOM volume in %s (a series needs at least 3 slices)' % folder)
        i = 0
        if len(volumes) > 1:
            labels = [s.label() for s in volumes]
            if choose is not None:
                i = choose(labels)
            elif not self.main.offscreen:
                item, ok = self.W.QInputDialog.getItem(self.main.win, 'MIROS', 'This folder holds %d image series. '
                                                       'Which one is the angiogram?' % len(volumes), labels, 0, False)
                if not ok:
                    return
                i = labels.index(item)
        series = volumes[i]
        self.main._busy(True)
        try:
            img = read_series(series)
        except RuntimeError as e:
            return self.main.error('could not read the DICOM series "%s": %s' % (series.label(), e))
        finally:
            self.main._busy(False)
        self.image_edit.setText(str(folder))
        self.load_image(folder, sitk_image=img)
        self.dicom = (series, img)
        if not self.case_edit.text() or self.case_edit.text().endswith(folder.name):
            self.case_edit.setText(str(Path.home() / 'miros_cases' / series.stem()))

    def _image_path_typed(self):
        p = Path(self.image_edit.text().strip()).expanduser()
        if not p.name or p == self.image_path:
            return
        if not p.exists():
            return self.main.error('no such file or folder: %s' % p)
        self.image_edit.setText(str(p))
        if p.is_dir():
            return self.open_dicom(p)
        self.load_image(p)

    def _browse_case_dir(self):
        dlg = self.W.QFileDialog(self.main.win, 'Case folder', self.case_edit.text() or str(Path.home()))
        dlg.setOption(self.W.QFileDialog.DontUseNativeDialog, True)
        dlg.setFileMode(self.W.QFileDialog.Directory)
        dlg.setOption(self.W.QFileDialog.ShowDirsOnly, True)
        if dlg.exec_() and dlg.selectedFiles():
            self.case_edit.setText(dlg.selectedFiles()[0])

    def load_image(self, path: Path, sitk_image=None):
        import pyvista as pv
        self.dicom = None
        if sitk_image is None and path.suffix.lower() in ('.vti', '.vtk'):   # VTK images: read them directly
            grid = pv.read(str(path))
            if not isinstance(grid, pv.ImageData):
                return self.main.error('%s is a %s, not an image volume' % (path.name, type(grid).__name__))
            name = grid.point_data.active_scalars_name or (list(grid.point_data.keys()) or [None])[0]
            if name is None:
                return self.main.error('%s carries no point data to show' % path.name)
            if name != 'intensity':
                grid.point_data['intensity'] = grid.point_data[name]      # same buffer, no copy
            size, spacing = grid.dimensions, grid.spacing
        else:
            try:
                import SimpleITK as sitk
            except ImportError:
                return self.main.error('SimpleITK is needed to read images: run the MIROS installer again (docs/install.md)')
            from ..io.image import read_volume
            try:
                img = sitk_image if sitk_image is not None else read_volume(path)   # a single .dcm reads its series
            except (RuntimeError, ValueError) as e:
                return self.main.error('could not read %s: %s' % (path.name, e))
            arr = sitk.GetArrayFromImage(img)                   # z, y, x
            grid = pv.ImageData(dimensions=img.GetSize(), spacing=img.GetSpacing(), origin=img.GetOrigin())
            d = np.asarray(img.GetDirection()).reshape(3, 3)
            if hasattr(grid, 'direction_matrix'):
                grid.direction_matrix = d
            grid.point_data['intensity'] = np.ascontiguousarray(arr.ravel(order='C'))
            size, spacing = img.GetSize(), img.GetSpacing()
        self.image = grid
        self.image_path = path
        extent = max(np.asarray(size) * np.asarray(spacing))
        from ..io.image import is_dicom
        mm = extent > 60 or is_dicom(path)            # DICOM coordinates are millimetres by definition
        self.units.blockSignals(True)                 # a new image, not a correction: convert nothing
        self.units.setCurrentText('mm' if mm else 'cm')
        self.units.blockSignals(False)
        self._units = self.units.currentText()
        self.radius_unit.setText('[%s]' % self._units)
        self.units_hint.setText('DICOM: millimetres' if is_dicom(path) else 'extent %.1f, spacing %s → looks like %s' % (
            extent, 'x'.join('%.2f' % s for s in spacing), 'mm' if mm else 'cm'))
        self.radius.setValue(10.0 if mm else 1.0)
        if not self.case_edit.text():
            stem = path.name.split('.')[0]
            self.case_edit.setText(str(Path.home() / 'miros_cases' / stem))
        self.main.viewer.show_image(grid)
        self.main.status('loaded %s (%s)' % (path.name, 'x'.join(str(s) for s in size)))

    # ---- model ----------------------------------------------------------
    def _model_status(self):
        from ..models import find_model_folder
        name = self.model.currentData()
        ok = find_model_folder(name) is not None if name else False
        self.model_status.setText('ready' if ok else 'not downloaded')
        self.model_status.setStyleSheet('color: green' if ok else 'color: #b3261e')
        self.download_btn.setEnabled(not ok)

    def _download(self):
        from ..models import MODELS, download
        name = self.model.currentData()
        if self._download_thread is not None:
            return
        self.download_btn.setEnabled(False)
        self.model_status.setText('downloading… 0%')
        state = {'pct': 0.0, 'done': False, 'error': None}

        def progress(done, total):
            state['pct'] = 100.0 * done / total if total else 0.0

        def work():
            try:
                download(name, progress=progress)
            except Exception as e:                       # noqa: BLE001
                state['error'] = str(e)
            state['done'] = True

        self._download_thread = threading.Thread(target=work, daemon=True)
        self._download_thread.start()
        timer = self.QtCore.QTimer(self.widget)

        def tick():
            if state['done']:
                timer.stop()
                self._download_thread = None
                if state['error']:
                    self.main.error('download failed: %s' % state['error'])
                self._model_status()
            else:
                self.model_status.setText('downloading… %.0f%% (%.0f MB)' % (state['pct'], MODELS[name]['size'] / 1e6))
        timer.timeout.connect(tick)
        timer.start(250)

    # ---- the demo scan ----------------------------------------------------
    def try_demo(self, folder: Optional[Path] = None, wait: bool = False, download=None, run: bool = True):
        """
        Download the demo scan (once) into a case with its seed, inflow and
        targets, fetch the SeqSeg weights if they are missing, open the case
        and run it from segmentation to the report. In the background, so the
        window stays alive; `wait`, `download` and `run` are for tests.
        """
        from .. import demo
        d = Path(folder) if folder else Path.home() / 'miros_cases' / demo.CASE_NAME
        if self._download_thread is not None:
            return
        state = {'what': 'the demo scan', 'pct': 0.0, 'done': False, 'error': None}

        def progress(done, total):
            state['pct'] = 100.0 * done / total if total else 0.0

        def work():
            try:
                demo.create_demo_case(d, progress=progress, download=download)
                if not demo.weights_ready():
                    state.update(what='the SeqSeg weights (once)', pct=0.0)
                    demo.fetch_weights(progress=progress)
            except Exception as e:                       # noqa: BLE001 - shown in the window
                state['error'] = '%s could not be fetched: %s' % (state['what'], e)
            state['done'] = True

        def finish():
            self._download_thread = None
            self.demo_btn.setEnabled(True)
            if state['error']:
                return self.main.error(state['error'])
            self.main.load_case(d, show_model=False)
            self._model_status()
            self.message.setText('demo case in %s: seed, inflow and targets are set. It runs from segmentation to '
                                 'the report on the Run step; the Results step opens when it is done.' % d)
            if run:
                self.main.start_run(None, False)
            else:
                self.main.tabs.setCurrentIndex(self.main.TAB_SEGMENT)

        self.demo_btn.setEnabled(False)
        self.main.status('fetching the demo scan…')
        self._download_thread = threading.Thread(target=work, daemon=True)
        self._download_thread.start()
        if wait:
            self._download_thread.join()
            return finish()
        timer = self.QtCore.QTimer(self.widget)

        def tick():
            if state['done']:
                timer.stop()
                finish()
            else:
                self.main.status('fetching %s… %.0f%%' % (state['what'], state['pct']))
        timer.timeout.connect(tick)
        timer.start(200)

    # ---- case -----------------------------------------------------------
    def create_case(self):
        from ..config import write_template
        img = self.image_edit.text().strip()
        d = self.case_edit.text().strip()
        if not img or not Path(img).exists():
            return self.main.error('choose an image file or a DICOM folder')
        if not d:
            return self.main.error('choose a case folder')
        d = Path(d).resolve()
        d.mkdir(parents=True, exist_ok=True)
        y = d / 'case.yaml'
        if y.exists() and not self.main.offscreen:
            r = self.W.QMessageBox.question(self.main.win, 'MIROS', '%s exists. Open it instead?' % y)
            if r == self.W.QMessageBox.Yes:
                return self.main.load_case(d)
            return
        from ..cli import _case_relative
        if self.dicom is not None:                # the case keeps one volume file, not the scanner's folder
            from ..io.image import write_volume
            series, sitk_img = self.dicom
            self.main.status('saving the DICOM series as one volume in the case…')
            self.main._busy(True)
            try:
                img = str(write_volume(sitk_img, d / 'input' / (series.stem() + '.mha')))
            finally:
                self.main._busy(False)
        write_template(y, name=d.name, surface=None, units=self.units.currentText(), inlet=None,
                       inflow_file='input/inflow.flow', inflow_source='gui', outlet_names=None,
                       image=_case_relative(Path(img).resolve(), d), image_units=self.units.currentText(),
                       seg_model=self.model.currentData())
        self.main.load_case(d, show_model=False)
        self._set_seeding_enabled(True)
        self.main.status('created %s' % y)
        self.message.setText('case created — now place the seeds and press Segment')

    def load_from_case(self):
        """Fill the page from the loaded case's segmentation section."""
        case = self.main.case
        sg = case.config.segmentation
        if not sg.image:
            return
        self.image_edit.setText(str(case.resolve(sg.image)))
        self.case_edit.setText(str(case.dir))
        self.units.setCurrentText(sg.units)
        i = self.model.findData(sg.model)
        if i >= 0:
            self.model.setCurrentIndex(i)
        self._fill_tracing_configs()
        if sg.config_name and ('/' in sg.config_name or sg.config_name.endswith('.yaml')):
            self.tracing.insertItem(1, 'this case: %s' % sg.config_name, sg.config_name)
        j = self.tracing.findData(sg.config_name or '')
        self.tracing.setCurrentIndex(max(j, 0))
        self.steps.setValue(sg.max_steps)
        self.branches.setValue(sg.max_branches)
        self.steps_branch.setValue(sg.max_steps_per_branch)
        self.centerline_box.setChecked(bool(sg.extract_centerline))
        self.seeds = [dict(point=list(s.point), direction=list(s.direction), radius=float(s.radius)) for s in sg.seeds]
        self._set_seeding_enabled(True)
        self._refresh_seed_table()
        if self.image is None or self.image_path != case.resolve(sg.image):
            try:
                self.load_image(case.resolve(sg.image))
            except Exception as e:                       # noqa: BLE001
                self.main.error(str(e))
        self.main.viewer.show_seeds(self.seeds)

    # ---- seeds ----------------------------------------------------------
    def _toggle_pick(self, on):
        if on and self.main.case is None:
            self.pick_btn.setChecked(False)
            return self.main.error('create the case from this image first (button above), then place the seeds')
        if self.image is None:
            self.pick_btn.setChecked(False)
            return self.main.error('load an image first')
        if self.main.viewer._image is not self.image:      # only when something else was on screen
            self.main.viewer.show_image(self.image)
        self.main.viewer.show_seeds(self.seeds)
        if on:
            self.pending = None
            self.pick_hint.setText('click the START point on a slice')
            self.main.viewer.enable_slice_picking(self._picked_point)
        else:
            self.pick_hint.setText('')
            self.main.viewer.disable_pick()

    def _picked_point(self, point):
        p = [float(v) for v in np.asarray(point).ravel()[:3]]
        if self.pending is None:
            self.pending = p
            self.pick_hint.setText('start %s — now click the DIRECTION point, a little further along the vessel' % np.round(p, 2).tolist())
            self.main.viewer.show_seeds(self.seeds, pending=p)
            return
        self.seeds.append(dict(point=self.pending, direction=p, radius=float(self.radius.value())))
        self.pending = None
        self.pick_hint.setText('seed added — click for another START point, or untick the button')
        self._refresh_seed_table()
        self.main.viewer.show_seeds(self.seeds)

    def _refresh_seed_table(self):
        W = self.W
        self.seed_table.setRowCount(len(self.seeds))
        for r, s in enumerate(self.seeds):
            self.seed_table.setItem(r, 0, W.QTableWidgetItem(', '.join('%.2f' % v for v in s['point'])))
            self.seed_table.setItem(r, 1, W.QTableWidgetItem(', '.join('%.2f' % v for v in s['direction'])))
            self.seed_table.setItem(r, 2, W.QTableWidgetItem('%.2f' % s['radius']))
            b = W.QPushButton('remove')
            b.clicked.connect(lambda _=False, i=r: self._remove_seed(i))
            self.seed_table.setCellWidget(r, 3, b)

    def _remove_seed(self, i):
        if 0 <= i < len(self.seeds):
            del self.seeds[i]
            self._refresh_seed_table()
            self.main.viewer.show_seeds(self.seeds)

    def save_seeds(self):
        from ..config_edit import set_seeds, set_values
        if self.main.case is None:
            return self.main.error('create the case first')
        if not self.seeds:
            return self.main.error('place at least one seed')
        set_values(self.main.case.yaml, {'segmentation.units': self.units.currentText(),
                                         'segmentation.model': self.model.currentData(),
                                         'segmentation.config_name': self.tracing.currentData() or '',
                                         'segmentation.max_steps': int(self.steps.value()),
                                         'segmentation.max_branches': int(self.branches.value()),
                                         'segmentation.max_steps_per_branch': int(self.steps_branch.value()),
                                         'segmentation.extract_centerline': self.centerline_box.isChecked()})
        set_seeds(self.main.case.yaml, self.seeds)
        self.main.refresh_status()
        self.message.setText('saved %d seed(s) to %s' % (len(self.seeds), self.main.case.yaml))
        self.main.status('seeds saved')

    def run_segment(self):
        from ..models import find_model_folder
        if self.main.case is None:
            return self.main.error('create the case first')
        if not self.seeds:
            return self.main.error('place at least one seed')
        if find_model_folder(self.model.currentData()) is None:
            return self.main.error('download the model first')
        self.save_seeds()
        self.pick_btn.setChecked(False)
        self.main.start_run(None, False, until='segment', on_done=self._segment_done)

    def _segment_done(self, status):
        if status != 'done':                  # stopped or failed: the Run step's log says what happened
            return
        self.main.load_case(self.main.case.dir)
        if self.main.outlets.planes:
            self.main.tabs.setCurrentIndex(self.main.TAB_OUTLETS)
            self.main.status('segmentation done — review the cuts that open the vessel ends')
        else:
            self.main.tabs.setCurrentIndex(self.main.TAB_MODEL)
            self.main.status('segmentation done')
