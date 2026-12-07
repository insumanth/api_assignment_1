"""How a pipeline step is executed.

The orchestrators (`run_preprocessing`, `run_eda`) call every step through a runner.
By default the step is a plain function call; the Prefect flow passes a runner that
executes each step as a named Prefect task, so the same code serves both.
"""

from collections.abc import Callable
from typing import Any

StepRunner = Callable[..., Any]


def run_directly(name: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Default runner: call the step function as-is (`name` is only used by Prefect)."""
    return fn(*args, **kwargs)
