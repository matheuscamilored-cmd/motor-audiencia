"""Pipeline em 6 estágios independentes: seed → collect → enrich → score → filter → export."""

from .collect import build_candidates, run_collect
from .context import Candidate, NullUI, RunContext, Settings, StopRun
from .enrich import run_enrich
from .export import export_leads, lead_to_record, run_export
from .filter import decide, run_filter
from .score import keyword_hits, score_lead, run_score
from .seed import run_seed

STAGES = ("seed", "collect", "enrich", "score", "filter", "export")

__all__ = [
    "STAGES", "Candidate", "NullUI", "RunContext", "Settings", "StopRun",
    "build_candidates", "decide", "export_leads", "keyword_hits", "lead_to_record", "score_lead",
    "run_seed", "run_collect", "run_enrich", "run_score", "run_filter", "run_export",
]
