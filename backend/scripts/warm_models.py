"""Download/load the local models once (used at Docker build time so containers start offline-ready)."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.pipeline.ocr import get_ocr_provider  # noqa: E402
from app.retrieval.embeddings import get_embedder  # noqa: E402
from app.retrieval.search import get_reranker  # noqa: E402

print("embedder:", get_embedder().tag, len(get_embedder().embed_query("warm up")))
print("reranker:", get_reranker().name)
ocr = get_ocr_provider()
if ocr:
    img = np.full((64, 256, 3), 255, dtype=np.uint8)
    ocr.recognize(img)
    print("ocr:", ocr.name)
