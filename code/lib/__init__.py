"""Agent library for the December 2026 Orchestrate challenge.

Layered design (see docs/07-recommended-architecture.md):

    evidence  -> CaseContext(as_of); the ONLY module that opens SQLite
    semantics -> supersede snapshots, classify measurement_definition, status
    spec      -> AskSpec parsed from the free-text question
    calc      -> pure metric functions; every number in the output
    policy    -> gates, special rules, objective policies, allocation
    creative  -> video segments, copy, image inspection
    render    -> number-slot substitution and row assembly
    verify    -> validator gate
    writer    -> output.csv

Guiding principle: code decides and computes; the model interprets and explains.
"""

__all__ = ["config"]
__version__ = "0.1.0"
