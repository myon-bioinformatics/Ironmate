"""The pinned Aoi fetch_module copy; its behavior is tested where it is maintained (Aoi tests/test_shared_fetch_module.py)."""
from pathlib import Path

from ironlib.vendor_loader import load_vendored


fm = load_vendored("ironmate_fetch_module", "vendor/fetch_module.py")


def test_vendor_module_is_the_pinned_copy():
    assert Path(fm.__file__).resolve() == Path(__file__).resolve().parents[1] / "vendor/fetch_module.py"
