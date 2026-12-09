import os

# Ryuk's published port is not available on this Docker Desktop setup.
os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")
