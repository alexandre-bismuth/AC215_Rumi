"""Download the models process_papers needs. Run once when the image is built (Dockerfile),
so the step itself never uses the network.

- Docling's layout and table models (PDF only; ~670 MB) -> DOCLING_ARTIFACTS_PATH
- the Qwen3 tokenizer at its pinned revision (~15 MB) -> HF_HOME
OCR, formula and picture-classification models are left out: we don't use them.
"""

import os
from pathlib import Path

import chunking
from docling.utils.model_downloader import download_models

download_models(
    Path(os.environ["DOCLING_ARTIFACTS_PATH"]),
    with_layout=True,
    with_tableformer=True,
    with_code_formula=False,
    with_picture_classifier=False,
    with_rapidocr=False,
)
chunking.load_tokenizer()
