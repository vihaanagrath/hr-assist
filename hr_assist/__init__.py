"""HR Assist: a RAG-based HR helpdesk prototype for the fictional Zenvora Technologies."""
# Some Linux hosts ship an old SQLite that the vector store (Chroma) rejects.
# If the newer bundled build is installed (see requirements.txt), use it instead.
try:
    import sys
    import pysqlite3  # noqa: F401
    sys.modules["sqlite3"] = sys.modules.pop("pysqlite3")
except ImportError:
    pass
