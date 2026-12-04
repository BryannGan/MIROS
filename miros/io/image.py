"""
Image volumes: the one reader for everything MIROS segments, a DICOM folder included.

    find_series(folder)        every DICOM series under a folder, most slices first
    read_volume(path, uid)     a SimpleITK image from a volume file, a DICOM folder, or one slice of a series
    write_volume(img, path)    .mha, keeping spacing, origin and orientation

Scans arrive from a scanner or PACS as DICOM: a folder of slice files, often
nested (DICOM/ST000/SE001/IM0001) and holding several series (scout, phases,
reformats). A series is converted once to .mha inside the case, because
SeqSeg reads one file and a case should carry one file, not a folder.
"""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

DICOM_SUFFIXES = ('.dcm', '.ima', '.dicom')
SERIES_UID = '0020|000e'
DESCRIPTION = '0008|103e'
MODALITY = '0008|0060'


@dataclass
class Series:
    uid: str
    folder: Path
    files: List[str] = field(default_factory=list)
    description: str = ''
    modality: str = ''

    @property
    def slices(self) -> int:
        return len(self.files)

    def label(self) -> str:
        return ' — '.join(p for p in (self.description or 'no description', self.modality,
                                      '%d slice%s' % (self.slices, '' if self.slices == 1 else 's')) if p)

    def stem(self) -> str:
        """A file name for the converted volume: the series description, else the folder's name."""
        s = re.sub(r'[^A-Za-z0-9_-]+', '_', self.description or self.folder.name).strip('_')
        return s[:60] or 'dicom'


def _tag(path: str, key: str) -> str:
    import SimpleITK as sitk
    r = sitk.ImageFileReader()
    r.SetFileName(path)
    try:
        r.ReadImageInformation()
    except RuntimeError:
        return ''
    return r.GetMetaData(key).strip() if r.HasMetaDataKey(key) else ''


def find_series(folder, max_depth: int = 8) -> List[Series]:
    """Every DICOM series in the folder and its subfolders, the one with the most slices first."""
    import SimpleITK as sitk
    folder = Path(folder)
    top = len(folder.parts)
    found: List[Series] = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        if len(Path(root).parts) - top >= max_depth:
            dirs[:] = []
        if not files:
            continue
        for uid in sitk.ImageSeriesReader.GetGDCMSeriesIDs(root) or ():
            names = list(sitk.ImageSeriesReader.GetGDCMSeriesFileNames(root, uid))
            if names:
                found.append(Series(uid, Path(root), names, _tag(names[0], DESCRIPTION), _tag(names[0], MODALITY)))
    found.sort(key=lambda s: -s.slices)
    return found


def is_dicom(path) -> bool:
    """A folder (searched for series) or a single DICOM slice file."""
    p = Path(path)
    return p.is_dir() or p.suffix.lower() in DICOM_SUFFIXES


def read_series(series: Series):
    import SimpleITK as sitk
    r = sitk.ImageSeriesReader()
    r.SetFileNames(series.files)
    return r.Execute()


def select_series(path, uid: Optional[str] = None) -> Series:
    """
    The series a DICOM path means: the one with `uid`, the one a slice file
    belongs to, or else the series with the most slices.
    """
    p = Path(path)
    if p.is_file():
        uid = uid or _tag(str(p), SERIES_UID)
        p = p.parent
    series = find_series(p)
    if not series:
        raise ValueError('no DICOM images in %s' % p)
    if uid:
        hit = next((s for s in series if s.uid == uid), None)
        if hit is None:
            raise ValueError('no DICOM series %s in %s' % (uid, p))
        return hit
    return series[0]


def read_volume(path, uid: Optional[str] = None):
    """A SimpleITK image from a volume file (.nii.gz, .mha, .nrrd, ...) or from DICOM."""
    import SimpleITK as sitk
    if is_dicom(path):
        s = select_series(path, uid)
        if s.slices < 3:
            raise ValueError('the DICOM series "%s" has %d slice(s); a volume needs many' % (s.label(), s.slices))
        return read_series(s)
    return sitk.ReadImage(str(path))


def write_volume(img, path) -> Path:
    import SimpleITK as sitk
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sitk.WriteImage(img, str(path), True)       # compressed; spacing, origin and direction travel with it
    return path


def dicom_fingerprint(path, uid: Optional[str] = None) -> str:
    """What identifies a DICOM series for the manifest: its files and their sizes."""
    import hashlib
    s = select_series(path, uid)
    h = hashlib.sha256(s.uid.encode())
    for f in s.files:
        h.update(('%s:%d;' % (os.path.relpath(f, s.folder), os.path.getsize(f))).encode())
    return 'dicom:' + h.hexdigest()[:32]
