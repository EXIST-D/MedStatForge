"""MedStatForge API package."""

import os

# PyMilvus calls load_dotenv() at import time. A checkout-local virtualenv
# would otherwise inherit unrelated Compose settings and model credentials.
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")
