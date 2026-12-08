"""Write the OpenAPI schema to a file (used to generate frontend types).

Run from backend/:  PM_DEV_MODE=1 uv run python -m app.scripts.export_openapi ../frontend/openapi.json
"""

import json
import sys

from app.main import app

out = sys.argv[1] if len(sys.argv) > 1 else "openapi.json"
with open(out, "w") as f:
    json.dump(app.openapi(), f, indent=2)
print(f"wrote {out}")
