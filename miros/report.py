"""
The one-page report: results/report.html, a single self-contained file
(pictures inside it) to open in any browser, print, or attach.

    the model           the wall, outlets labelled; coloured by the 1D cycle-mean pressure when there is a 1D result
    the summary         inflow, heart rate, inlet pressure achieved against the target, whether tuning converged
    the outlets         target and achieved flow share, flow, pressure (0D, and 1D when run), tuned RCR values
    the waveforms       one cycle of flow and pressure at the inlet and every outlet

The model picture is drawn with matplotlib, not OpenGL, so the report is made
the same way on a laptop, a server without a display, and CI.

Units are the user-facing ones: cm, mL/s, mmHg; resistances in mmHg·s/mL and
compliances in mL/mmHg (rcrt.dat keeps CGS).
"""
import base64
import datetime
import html
import io
import json
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from .io import inflow as IO
from .io import zerod as Z

DISCLAIMER = ('Research software. These are model estimates from a reduced-order simulation, not measurements, '
              'and are not for clinical decision-making.')
MAX_FACES = 60000                    # enough for a smooth picture; more only costs time
MIN_SPAN_MMHG = 10.0                 # the wall's colour scale spans at least this much pressure


def _png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format='png', dpi=150, bbox_inches='tight')
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')


def _colors(names: List[str]) -> Dict[str, str]:
    import matplotlib
    cmap = matplotlib.colormaps['tab10']
    return {n: matplotlib.colors.to_hex(cmap(i % 10)) for i, n in enumerate(names)}


def _view(points: np.ndarray):
    """
    Screen axes for a picture of the whole tree: vertical along the longest
    extent (head up when the scan says which way that is), horizontal along
    the next, looking along the thinnest.
    """
    c = points - points.mean(axis=0)
    _, _, vt = np.linalg.svd(c[:: max(1, len(c) // 20000)], full_matrices=False)
    up, right = vt[0], vt[1]
    if abs(up[2]) > 0.5 and up[2] < 0:            # image coordinates: +z is superior in RAS and LPS alike
        up = -up
    toward = np.cross(right, up)                  # right-handed: the viewer looks along -toward
    return right, up, toward


def wall_picture(surface, caps: dict, outlet_colors: Dict[str, str], values: Optional[np.ndarray] = None,
                 label: str = '', min_span: float = 0.0):
    """
    The wall seen from the front, shaded, each cap named where it sits.
    `values`, one per surface point, colour it (with a colour bar).
    """
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection
    import pyvista as pv

    surf = pv.wrap(surface).triangulate()
    if surf.n_cells > MAX_FACES:
        full = np.asarray(surf.points)
        surf = surf.decimate(1.0 - MAX_FACES / surf.n_cells)
        if values is not None:                    # decimation drops point data: carry it over from the nearest point
            from scipy.spatial import cKDTree
            values = np.asarray(values)[cKDTree(full).query(np.asarray(surf.points))[1]]
    pts = np.asarray(surf.points)
    faces = surf.faces.reshape(-1, 4)[:, 1:]
    right, up, toward = _view(pts)
    xy = np.c_[pts @ right, pts @ up]
    tri = pts[faces]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normals /= np.linalg.norm(normals, axis=1, keepdims=True) + 1e-30
    light = 0.45 + 0.55 * np.abs(normals @ toward)
    order = np.argsort((tri @ toward).mean(axis=1))          # far faces first, near ones painted over them

    fig, ax = plt.subplots(figsize=(4.6, 5.6))
    if values is not None:
        v = np.asarray(values, dtype=float)[faces].mean(axis=1)
        lo, hi = float(np.nanmin(v)), float(np.nanmax(v))
        if hi - lo < min_span:                  # a small difference must not fill the whole colour range
            mid = 0.5 * (lo + hi)
            lo, hi = mid - 0.5 * min_span, mid + 0.5 * min_span
        norm = matplotlib.colors.Normalize(lo, hi)
        cmap = matplotlib.colormaps['plasma']
        rgb = cmap(norm(v))[:, :3]
    else:
        rgb = np.tile([0.80, 0.80, 0.82], (len(faces), 1))
    rgb = np.clip(rgb * light[:, None], 0, 1)
    col = PolyCollection(xy[faces][order], facecolors=rgb[order], edgecolors=rgb[order], linewidths=0.15)
    ax.add_collection(col)
    (x0, y0), (x1, y1) = xy.min(axis=0), xy.max(axis=0)
    px, py = 0.12 * max(x1 - x0, 0.5 * (y1 - y0)), 0.05 * (y1 - y0)   # room for a label on an outlet at the edge
    ax.set_xlim(x0 - px, x1 + px)
    ax.set_ylim(y0 - py, y1 + py)
    ax.set_aspect('equal')
    ax.axis('off')
    for name, c in caps.items():
        p = np.asarray(c['centroid'], dtype=float)
        color = '#222222' if c.get('inlet') else outlet_colors.get(name, '#222222')
        ax.annotate('inlet' if c.get('inlet') else name, (p @ right, p @ up), fontsize=8, color='white',
                    ha='center', va='center', fontweight='bold',
                    bbox=dict(boxstyle='round,pad=0.25', fc=color, ec='none', alpha=0.9))
    if values is not None:
        sm = matplotlib.cm.ScalarMappable(norm=norm, cmap=cmap)
        cb = fig.colorbar(sm, ax=ax, fraction=0.04, pad=0.02)
        cb.set_label(label, fontsize=8)
        cb.ax.tick_params(labelsize=7)
    # a scale bar, so sizes can be read off the picture
    span = xy[:, 0].max() - xy[:, 0].min()
    k = 10 ** np.floor(np.log10(max(span / 4, 1e-6)))
    bar = max(m * k for m in (1, 2, 5) if m * k <= max(span / 4, k))     # 1, 2 or 5 x 10^n, about a quarter wide
    ax.plot([x0, x0 + bar], [y0, y0], color='k', lw=2)
    ax.text(x0 + bar / 2, y0, '%g cm\n' % bar, ha='center', va='bottom', fontsize=7)
    out = _png(fig)
    plt.close(fig)
    return out


def waveform_picture(last, vmap, names: List[str], outlet_colors: Dict[str, str], t_in, q_in):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, (af, ap) = plt.subplots(1, 2, figsize=(9.6, 3.0))
    af.plot(t_in - t_in[0], q_in, color='#222222', lw=1.8, label='inflow')
    inlet = last[last['name'] == vmap.inlet_vessel]
    ap.plot(inlet['time'] - inlet['time'].min(), inlet['pressure_in'] / Z.MMHG_TO_CGS, color='#222222', lw=1.8,
            label='inlet')
    for cap in names:
        seg = last[last['name'] == vmap.outlet_vessel[cap]]
        tt = seg['time'] - seg['time'].min()
        af.plot(tt, seg['flow_out'], color=outlet_colors[cap], lw=1.2, label=cap)
        ap.plot(tt, seg['pressure_out'] / Z.MMHG_TO_CGS, color=outlet_colors[cap], lw=1.2, label=cap)
    af.set_title('flow', fontsize=9); af.set_ylabel('mL/s', fontsize=8)
    ap.set_title('pressure', fontsize=9); ap.set_ylabel('mmHg', fontsize=8)
    for a in (af, ap):
        a.set_xlabel('time in the cycle [s]', fontsize=8)
        a.tick_params(labelsize=7)
        a.grid(alpha=0.3)
    ap.legend(fontsize=7, frameon=False, loc='center left', bbox_to_anchor=(1.0, 0.5))
    fig.tight_layout()
    out = _png(fig)
    plt.close(fig)
    return out


def _oned_outlets(case, vmap, names) -> Dict[str, dict]:
    """
    1D systolic / diastolic / mean pressure per outlet. The 1D outlet columns
    are named by vessel; the outlet's vessel comes from the 0D JSON and the
    branch is what both models share (their segment counts may differ).
    """
    import pandas as pd
    f = case.results_1d / 'extracted_results_pressure_mmHg.csv'
    if not f.exists():
        return {}
    df = pd.read_csv(f)
    out = {}
    for cap in names:
        branch = vmap.outlet_vessel[cap].split('_seg')[0] + '_seg'
        cols = [c for c in df.columns if c.startswith(branch)]
        if len(cols) == 1:
            p = df[cols[0]].to_numpy(dtype=float)
            out[cap] = dict(systolic=float(p.max()), diastolic=float(p.min()), mean=float(p.mean()))
    return out


def _oned_wall_pressure(case, surface) -> Optional[np.ndarray]:
    """Cycle-mean 1D pressure on every wall point, from its nearest centerline point (as in the window)."""
    import pyvista as pv
    from scipy.spatial import cKDTree
    f = case.results_1d / 'extracted_results.vtp'
    if not f.exists():
        return None
    cl = pv.read(str(f))
    keys = [k for k in cl.point_data.keys() if k.startswith('pressure_mmHg_')]
    if not keys:
        return None
    mean = np.mean([np.asarray(cl.point_data[k], dtype=float) for k in keys], axis=0)
    return mean[cKDTree(cl.points).query(np.asarray(surface.points))[1]]


def _fmt_p(p: Optional[dict]) -> str:
    if not p:
        return '—'
    return '%.0f / %.0f <span class="dim">(%.0f)</span>' % (p['systolic'], p['diastolic'], p['mean'])


def build(case) -> str:
    """The report for a case whose 0D results exist, as one HTML string."""
    import pandas as pd
    import pyvista as pv
    from . import __version__
    from .io.rcrt import read_rcrt

    names = case.outlet_names()
    colors = _colors(names)
    cfg = Z.load(case.zerod_tuned_json)
    vmap = Z.VesselMap(cfg, names)
    summary = json.loads((case.results_0d / '0D_summary.json').read_text(encoding='utf-8'))
    rep = json.loads(case.tuning_report.read_text(encoding='utf-8')) if case.tuning_report.exists() else {}
    rcr = read_rcrt(case.rcrt) if case.rcrt.exists() else {}
    t_in, q_in = IO.read_inflow(case.inflow_work)
    T = float(summary['cycle_duration_s'])
    last = Z.last_cycle(pd.read_csv(case.results_0d / '0D_results.csv'), T)

    caps = case.caps_info().get('caps', {}) if case.caps_json.exists() else {}
    surface_file = case.surface_work if case.surface_work.exists() else case.resolve(case.config.model.surface)
    surface = pv.read(str(surface_file))
    wall_p = _oned_wall_pressure(case, surface)
    model_png = wall_picture(surface, caps, colors, wall_p, '1D cycle-mean pressure [mmHg]', min_span=MIN_SPAN_MMHG)
    wave_png = waveform_picture(last, vmap, names, colors, t_in, q_in)
    oned = _oned_outlets(case, vmap, names)

    targets = rep.get('targets', {})
    split_target = targets.get('flow_split', {})
    achieved_p = (rep.get('achieved') or {}).get('pressure') or summary['inlet']['pressure_mmHg']
    target_txt = '%g / %g' % (targets['systolic'], targets['diastolic']) if 'systolic' in targets else '—'
    if targets.get('mean') is not None:
        target_txt += ' (%g)' % targets['mean']
    if rep:
        n = rep.get('solves', 0)
        tuned = ('converged in %d solve%s' % (n, '' if n == 1 else 's') if rep.get('converged') else
                 '<span class="warn">stopped: %s</span>' % html.escape(str(rep.get('stop_reason', ''))))
        if rep.get('note'):
            tuned += '<br><span class="warn">%s</span>' % html.escape(rep['note'])
    else:
        tuned = '—'
    stats = {s['outlet']: s for s in summary['outlets']}
    R = Z.MMHG_TO_CGS                       # dyn/cm² per mmHg: R [mmHg·s/mL] = R_cgs / R, C [mL/mmHg] = C_cgs * R

    rows = []
    for cap in names:
        s = stats[cap]
        r = rcr.get(cap)
        rows.append('<tr><td><span class="sw" style="background:%s"></span>%s</td><td>%s</td><td>%.1f</td>'
                    '<td>%.1f</td><td>%s</td>%s<td>%s</td><td>%s</td><td>%s</td></tr>' % (
                        colors[cap], html.escape(cap),
                        '%.1f' % (100 * split_target[cap]) if cap in split_target else '—',
                        s['flow_split_pct'], s['mean_flow_mL_s'],
                        _fmt_p(dict(systolic=s['systolic_mmHg'], diastolic=s['diastolic_mmHg'],
                                    mean=s['mean_pressure_mmHg'])),
                        '<td>%s</td>' % _fmt_p(oned.get(cap)) if oned else '',
                        '%.3g' % (r['Rp'] / R) if r else '—', '%.3g' % (r['C'] * R) if r else '—',
                        '%.3g' % (r['Rd'] / R) if r else '—'))

    tz = getattr(np, 'trapezoid', None) or np.trapz
    mean_q = float(tz(q_in, t_in) / (t_in[-1] - t_in[0]))
    cfgc = case.config
    source = ('image %s (SeqSeg, model %s)' % (cfgc.segmentation.image, cfgc.segmentation.model)
              if cfgc.segmentation.image else 'surface %s' % (cfgc.model.surface or ''))
    bc = cfgc.boundary_conditions
    by_area = bc.mode == 'tune' and bc.split_by_area and not bc.flow_split
    facts = [
        ('inflow', '%.1f mL/s mean, %.0f mL/s peak (%.2f L/min)' % (mean_q, float(np.max(q_in)), mean_q * 0.06)),
        ('cardiac cycle', '%.3f s (%.0f beats/min)' % (T, 60.0 / T)),
        ('inlet pressure', '%s mmHg <span class="dim">systolic / diastolic (mean)</span>' % _fmt_p(achieved_p)),
        ('target', '%s mmHg at %s%s' % (target_txt, html.escape(str(targets.get('at', 'inlet'))),
                                        '; flow shared by outlet area' if by_area else '')),
        ('tuning', tuned),
        ('outlets', '%d' % len(names)),
        ('model', html.escape(source)),
    ]
    oned_head = '<th>1D pressure<br><span class="dim">sys / dia (mean)</span></th>' if oned else ''
    page = TEMPLATE.format(
        title=html.escape(cfgc.name), when=datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
        version=html.escape(__version__), disclaimer=html.escape(DISCLAIMER),
        model_png=model_png, wave_png=wave_png,
        model_caption=('Wall coloured by the 1D cycle-mean pressure (each wall point takes the value of its '
                       'nearest centerline point).' if wall_p is not None else
                       'The model and its outlets. Run with the 1D simulation enabled to colour it by pressure.'),
        facts='\n'.join('<tr><th>%s</th><td>%s</td></tr>' % (k, v) for k, v in facts),
        oned_head=oned_head, rows='\n'.join(rows),
        case_dir=html.escape(str(case.dir)))
    return page


def write(case) -> Path:
    out = case.results / 'report.html'
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, 'w', encoding='utf-8', newline='\n') as f:
        f.write(build(case))
    return out


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>MIROS report: {title}</title>
<style>
  @page {{ size: A4; margin: 12mm; }}
  body {{ font: 13px/1.45 -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; color: #1d1d1f;
          max-width: 1000px; margin: 24px auto; padding: 0 20px; }}
  h1 {{ font-size: 21px; margin: 0; }}
  h2 {{ font-size: 14px; margin: 18px 0 6px; text-transform: uppercase; letter-spacing: .04em; color: #555; }}
  .meta {{ color: #666; font-size: 12px; margin-top: 2px; }}
  .note {{ background: #fff6e0; border-left: 3px solid #e0a800; padding: 6px 10px; margin: 12px 0; font-size: 12px; }}
  .top {{ display: flex; gap: 24px; align-items: flex-start; }}
  .top figure {{ flex: 0 0 360px; margin: 0; }}
  .top figure img {{ width: 100%; }}
  figcaption {{ font-size: 11px; color: #666; }}
  table {{ border-collapse: collapse; width: 100%; }}
  th, td {{ text-align: left; padding: 4px 8px; border-bottom: 1px solid #e5e5e5; vertical-align: top; }}
  .facts th {{ width: 120px; color: #555; font-weight: 600; }}
  .outlets th {{ font-size: 12px; color: #555; background: #f6f6f6; }}
  .outlets td {{ font-variant-numeric: tabular-nums; }}
  .dim {{ color: #888; font-size: 11px; }}
  .warn {{ color: #9a6700; }}
  .sw {{ display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px; }}
  .wave img {{ width: 100%; }}
  footer {{ color: #888; font-size: 11px; margin-top: 18px; }}
  @media print {{ body {{ margin: 0; max-width: none; }} .top figure {{ flex-basis: 300px; }} }}
</style>
</head>
<body>
<h1>{title}</h1>
<div class="meta">MIROS {version} · {when}</div>
<div class="note">{disclaimer}</div>

<div class="top">
  <figure><img src="{model_png}" alt="the model"><figcaption>{model_caption}</figcaption></figure>
  <div style="flex: 1">
    <h2 style="margin-top: 0">Summary</h2>
    <table class="facts">
{facts}
    </table>
  </div>
</div>

<h2>Outlets</h2>
<table class="outlets">
<tr><th>outlet</th><th>target<br>share %</th><th>achieved<br>share %</th><th>mean flow<br>mL/s</th>
<th>0D pressure<br><span class="dim">sys / dia (mean)</span></th>{oned_head}
<th>R<sub>p</sub><br><span class="dim">mmHg·s/mL</span></th><th>C<br><span class="dim">mL/mmHg</span></th>
<th>R<sub>d</sub><br><span class="dim">mmHg·s/mL</span></th></tr>
{rows}
</table>

<h2>One cardiac cycle</h2>
<div class="wave"><img src="{wave_png}" alt="flow and pressure waveforms"></div>

<footer>Case folder: {case_dir}. Pressures in mmHg; flows in mL/s; the full results are in results/0D and results/1D.</footer>
</body>
</html>
"""
