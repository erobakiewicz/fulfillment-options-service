"""Bootstrap smoke test verifying package installation and test harness."""

import pytest

from fulfillment_options import __version__


@pytest.mark.unit
def test_package_version_is_defined() -> None:
    """Verify the package imports cleanly during Phase 0 bootstrap."""
    assert __version__ == "0.1.0"
