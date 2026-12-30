"""What the executor asks of the driver."""

from unittest.mock import Mock

import pytest

from medusa_runner.executor import ActionExecutor
from medusa_runner.models import TRANSFER_DEFAULTS


@pytest.mark.parametrize("value, passed", [(True, {"consider_dead_volume": True}), (False, {})])
def test_dead_volume_option_is_only_passed_when_on(quiet_logger, value, passed):
    """The published medusa-sdl rejects the option."""
    executor = ActionExecutor(quiet_logger)
    executor.medusa = Mock()
    executor._execute_transfer("A", "B", 1.0, {**TRANSFER_DEFAULTS, "clean_count": 0, "consider_dead_volume": value})
    options = executor.medusa.transfer_volumetric.call_args.kwargs
    assert {k: v for k, v in options.items() if k == "consider_dead_volume"} == passed
