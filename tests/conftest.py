import os
import tempfile
from pathlib import Path

os.environ.setdefault("LOAN_DESK_DB", str(Path(tempfile.mkdtemp()) / "test.db"))
