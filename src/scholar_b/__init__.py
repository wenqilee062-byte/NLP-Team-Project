"""Member B: full-text retrieval, citation-intent evidence and agent decisions.

This package consumes member A's frozen reading handoff, retrieves and parses the
citing papers' full text, locates the citation passage, classifies its intent and
verifies the citing authors' identity, then emits ``evidence.json`` and
``process_log.json`` for member C.

Nothing here fabricates a judgment. Full-text that cannot be obtained, a citation
that cannot be located, a parse failure and a budget stop are all recorded as such
with an explicit reason; they are never silently converted into a positive or
negative citation label.
"""

__version__ = "0.1.0"
