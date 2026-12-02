"""DICOM in: a scanner export (nested folders, files without extension, a scout and two volumes) reads as a volume."""
import locale
import os

import numpy as np
import pytest

sitk = pytest.importorskip('SimpleITK')

from miros.io import image as I  # noqa: E402

SPACING = (0.7, 0.7, 1.25)
ORIGIN = (-80.0, -120.5, 300.0)


def write_series(folder, n_slices, uid, description, modality='CT', size=16):
    """
    One DICOM series the way a PACS export writes it: a file per slice, no extension.
    GDCM's writer sets the process locale to "C" (ASCII) and leaves it there, which
    would break every later text read that relies on the locale; it is put back.
    (MIROS itself only reads DICOM, which leaves the locale alone.)
    """
    saved = locale.setlocale(locale.LC_ALL)
    try:
        return _write_series(folder, n_slices, uid, description, modality, size)
    finally:
        locale.setlocale(locale.LC_ALL, saved)


def _write_series(folder, n_slices, uid, description, modality, size):
    arr = (np.arange(n_slices * size * size, dtype=np.int16).reshape(n_slices, size, size) % 400) - 100
    img = sitk.GetImageFromArray(arr)
    img.SetSpacing(SPACING)
    img.SetOrigin(ORIGIN)
    folder.mkdir(parents=True, exist_ok=True)
    w = sitk.ImageFileWriter()
    w.SetImageIO('GDCMImageIO')
    w.KeepOriginalImageUIDOn()
    for i in range(n_slices):
        sl = img[:, :, i]
        for key, value in (('0020|000e', uid), ('0020|000d', uid + '.0'), ('0008|103e', description),
                           ('0008|0060', modality), ('0020|0037', '1\\0\\0\\0\\1\\0'),
                           ('0020|0032', '\\'.join('%g' % v for v in img.TransformIndexToPhysicalPoint((0, 0, i)))),
                           ('0020|0013', str(i + 1)), ('0018|0050', '%g' % SPACING[2]),
                           ('0008|0018', '%s.%d' % (uid, i + 1))):
            sl.SetMetaData(key, value)
        w.SetFileName(str(folder / ('IM%04d' % (i + 1))))
        w.Execute(sl)
    return img


@pytest.fixture
def export(tmp_path):
    root = tmp_path / 'patient01'
    write_series(root / 'DICOM' / 'ST0' / 'SE1', 1, '1.2.826.0.1.3680043.2.1125.1', 'Scout')
    write_series(root / 'DICOM' / 'ST0' / 'SE2', 12, '1.2.826.0.1.3680043.2.1125.2', 'CTA Aorta 1.0 arterial')
    write_series(root / 'DICOM' / 'ST0' / 'SE3', 8, '1.2.826.0.1.3680043.2.1125.3', 'Delayed', modality='CT')
    return root


def test_every_series_is_found_through_nested_folders_largest_first(export):
    series = I.find_series(export)
    assert [s.slices for s in series] == [12, 8, 1]
    assert series[0].description == 'CTA Aorta 1.0 arterial' and series[0].modality == 'CT'
    assert series[0].label() == 'CTA Aorta 1.0 arterial — CT — 12 slices'
    assert series[0].stem() == 'CTA_Aorta_1_0_arterial'


def test_a_folder_reads_as_its_largest_volume_in_scanner_coordinates(export):
    img = I.read_volume(export)
    assert img.GetSize() == (16, 16, 12)
    assert np.allclose(img.GetSpacing(), SPACING, atol=1e-4)
    assert np.allclose(img.GetOrigin(), ORIGIN, atol=1e-4)


def test_one_slice_file_reads_its_whole_series_and_a_scout_is_refused(export):
    one = sorted((export / 'DICOM' / 'ST0' / 'SE3').iterdir())[3]
    os.rename(one, one.with_suffix('.dcm'))                  # some exports name them .dcm
    assert I.read_volume(one.with_suffix('.dcm')).GetSize() == (16, 16, 8)
    with pytest.raises(ValueError, match='1 slice'):
        I.read_volume(export / 'DICOM' / 'ST0' / 'SE1')
    notes = export.parent / 'not_dicom'
    notes.mkdir()
    (notes / 'readme.txt').write_text('not an image', encoding='utf-8')
    with pytest.raises(ValueError, match='no DICOM'):
        I.read_volume(notes)


def test_the_converted_volume_keeps_the_geometry_seeds_are_placed_in(export, tmp_path):
    out = I.write_volume(I.read_volume(export), tmp_path / 'case' / 'input' / 'cta.mha')
    back = sitk.ReadImage(str(out))
    assert back.GetSize() == (16, 16, 12)
    assert np.allclose(back.GetSpacing(), SPACING, atol=1e-4) and np.allclose(back.GetOrigin(), ORIGIN, atol=1e-4)
    assert np.array_equal(sitk.GetArrayFromImage(back), sitk.GetArrayFromImage(I.read_volume(export)))


def test_the_fingerprint_follows_the_series_files(export):
    a = I.dicom_fingerprint(export)
    assert a == I.dicom_fingerprint(export) and a.startswith('dicom:')
    f = sorted((export / 'DICOM' / 'ST0' / 'SE2').iterdir())[0]
    with open(f, 'ab') as fh:
        fh.write(b'\0\0')
    assert I.dicom_fingerprint(export) != a


def test_the_segment_stage_converts_a_dicom_folder_named_in_case_yaml(export, tmp_path):
    from types import SimpleNamespace
    from miros.stages.segment import _image_for_seqseg
    case = SimpleNamespace(work=tmp_path / 'work')
    out = _image_for_seqseg(case, export)
    assert out == tmp_path / 'work' / 'CTA_Aorta_1_0_arterial.mha' and sitk.ReadImage(str(out)).GetSize() == (16, 16, 12)


def test_the_window_opens_a_dicom_folder_asks_which_series_and_keeps_one_file_in_the_case(export, tmp_path):
    pytest.importorskip('qtpy')
    pytest.importorskip('pyvistaqt')
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from qtpy import QtWidgets
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from miros.config import load_config
    from miros.ui.app import MainWindow
    w = MainWindow(offscreen=True)
    errors, asked = [], []
    w.error = errors.append
    w.segment.open_dicom(export, choose=lambda labels: asked.append(labels) or 1)   # the second volume
    assert not errors and asked == [['CTA Aorta 1.0 arterial — CT — 12 slices', 'Delayed — CT — 8 slices']]
    assert w.segment.image.dimensions == (16, 16, 8) and w.segment.units.currentText() == 'mm'
    w.segment.case_edit.setText(str(tmp_path / 'case'))
    w.segment.create_case()
    assert not errors
    cfg = load_config(tmp_path / 'case' / 'case.yaml')
    assert cfg.segmentation.image == 'input/Delayed.mha' and cfg.segmentation.units == 'mm'
    assert sitk.ReadImage(str(tmp_path / 'case' / 'input' / 'Delayed.mha')).GetSize() == (16, 16, 8)
