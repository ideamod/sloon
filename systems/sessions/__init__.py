"""Public entry point for independent interactive command sessions."""

from .impl.tmux import execute

__all__ = ["execute"]
