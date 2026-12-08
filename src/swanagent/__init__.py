"""swanagent: one pipeline from a wave-modelling request to a checked SWAN run.

request (site description) -> spec (swangen YAML) -> .swn -> SWAN -> swancheck -> summary
"""
from .pipeline import run_spec, RunOutcome  # noqa: F401

__version__ = "0.1.0"
