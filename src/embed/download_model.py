"""Download the embedding model at its pinned revision (~1.2 GB) into HF_HOME. Run once when the
image is built (Dockerfile), so a Cloud Run cold start never waits on Hugging Face. A fine-tuned
model is a folder copied into the image with the code instead (README, "Serve a fine-tuned model").

It reads the model from the Dockerfile's settings, as main.py does, not from main.py: editing
main.py then doesn't download the model again.
"""

import os
from pathlib import Path

from huggingface_hub import snapshot_download

MODEL = os.environ["EMBED_MODEL"]
if not Path(MODEL).is_absolute():  # a Hugging Face id, not a folder in the image
    snapshot_download(MODEL, revision=os.environ["EMBED_MODEL_REVISION"])
