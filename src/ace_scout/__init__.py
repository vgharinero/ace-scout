"""ace-scout: tennis calendar, draws and results from several public sources, reconciled by consensus.

The public API is what this module exports (``__all__``). Everything else, submodules included,
is internal and can change in any release. See the README, "Stability".
"""

__version__ = "1.0.0rc1"

# The client reads __version__ for its User-Agent, so these come after it
from .http import HttpClient, SourceBlocked, SourceError, SourceNotFound  # noqa: E402
from .lifecycle import DrawState, Phase  # noqa: E402
from .models import (  # noqa: E402
    CATEGORIES,
    ROUNDS,
    SURFACES,
    TOURS,
    Category,
    Draw,
    Entry,
    Event,
    Fact,
    FactStatus,
    Match,
    MatchReport,
    Observation,
    Placeholder,
    Player,
    Results,
    Round,
    StatLeader,
    Surface,
    Tour,
)
from .registry import Registry, TournamentInfo  # noqa: E402
from .scout import Edition, Scout  # noqa: E402
from .sinks.json_sink import SCHEMA_VERSION, edition_dict  # noqa: E402

__all__ = [
    "CATEGORIES",
    "ROUNDS",
    "SCHEMA_VERSION",
    "SURFACES",
    "TOURS",
    "Category",
    "Draw",
    "DrawState",
    "Edition",
    "Entry",
    "Event",
    "Fact",
    "FactStatus",
    "HttpClient",
    "Match",
    "MatchReport",
    "Observation",
    "Phase",
    "Placeholder",
    "Player",
    "Registry",
    "Results",
    "Round",
    "Scout",
    "SourceBlocked",
    "SourceError",
    "SourceNotFound",
    "StatLeader",
    "Surface",
    "Tour",
    "TournamentInfo",
    "__version__",
    "edition_dict",
]
