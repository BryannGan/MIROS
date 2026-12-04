"""report: results/report.html, one page with the model, the tuned boundary conditions, the outlets and the waveforms."""
from ..manifest import file_hash, value_hash
from ..ui import console


def _sources(case):
    files = {'summary': case.results_0d / '0D_summary.json', 'results_0d': case.results_0d / '0D_results.csv',
             'zerod': case.zerod_tuned_json, 'inflow': case.inflow_work}
    optional = {'tuning': case.tuning_report, 'rcrt': case.rcrt, 'caps': case.caps_json, 'surface': case.surface_work}
    if case.config.simulation.run_1d:
        optional.update(oned=case.results_1d / 'extracted_results.vtp',
                        oned_outlets=case.results_1d / 'extracted_results_pressure_mmHg.csv')
    return files, optional


def inputs(case):
    files, optional = _sources(case)
    d = {k: file_hash(f) for k, f in files.items()}               # a missing 0D result: blocked, not run
    d.update({k: file_hash(f) for k, f in optional.items() if f.exists()})
    d['config'] = value_hash([case.config.name, case.config.section('boundary_conditions'),
                              case.config.section('segmentation'), case.config.section('model')])
    return d


def outputs(case):
    return [case.results / 'report.html']


def run(case):
    from ..report import write
    out = write(case)
    console.info("report: %s" % out)
    return outputs(case)
