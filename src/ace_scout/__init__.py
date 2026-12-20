"""ace-scout: tennis calendar, draws and results from several public sources, reconciled by consensus."""

__version__ = "0.6.0"

from .scout import Edition, Scout  # noqa: E402

__all__ = ["Edition", "Scout", "__version__"]
