"""Tell when an agent is going in circles, while it is still running."""

from .adapters import from_anthropic, from_openai
from .guard import Guard, LoopDetected, Rules, Verdict, scan

__all__ = ["Guard", "Rules", "Verdict", "LoopDetected", "scan", "from_anthropic", "from_openai"]
__version__ = "0.1.0"
