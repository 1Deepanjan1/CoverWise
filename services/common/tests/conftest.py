import sys
from pathlib import Path

COMMON_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(COMMON_DIR))

from coverwise_common.testing import setup_test_env  # noqa: E402

setup_test_env("common")
