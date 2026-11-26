"""Download the embedding model at its pinned revision (~1.2 GB) into HF_HOME. Run once when the
image is built (Dockerfile), so a Cloud Run cold start never waits on Hugging Face. A fine-tuned
model is a folder copied into the image with the code instead (README, "Serve a fine-tuned model").

The model comes from the build's settings, not from main.py, so this layer is built before the
code: changing main.py doesn't download the model again.
"""

import os
from pathlib import Path

from huggingface_hub import snapshot_download

MODEL, REVISION = os.environ["EMBED_MODEL"], os.environ["EMBED_MODEL_REVISION"]  # Dockerfile

if not Path(MODEL).is_absolute():  # a Hugging Face id, not a folder in the image
    snapshot_download(MODEL, revision=REVISION)
