import os
import tempfile
from pathlib import Path

# Point the app at a throwaway data dir BEFORE importing it.
_tmp = Path(tempfile.mkdtemp(prefix="pm-test-"))
os.environ["PM_DATA_DIR"] = str(_tmp)
os.environ["PM_DEV_AUTO_LOGIN"] = ""
os.environ["PM_DEV_MODE"] = "1"
os.environ["OPENAI_API_KEY"] = ""  # tests never call the real API
os.environ["DEEPSEEK_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""  # tests never call the real API
os.environ["S2_API_KEY"] = ""
os.environ["PM_ALLOWED_SOURCES"] = '["arxiv", "doi", "pdf_url", "upload"]'  # tests cover every source

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
