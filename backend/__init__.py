"""Nadlan2 Flask backend package."""
import os

# Arrow's default allocator keeps freed memory for reuse; on a small server the
# system allocator hands it back sooner. Must be set before pyarrow is imported.
os.environ.setdefault("ARROW_DEFAULT_MEMORY_POOL", "system")
