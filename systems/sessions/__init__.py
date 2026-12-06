"""Public entry points for interactive sessions and their tmux workspace."""

from .impl.tmux import execute, kill, register_interface
from .impl.workspace import open_workspace

__all__ = ["execute", "kill", "open_workspace", "register_interface"]
