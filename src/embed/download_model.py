"""Download the embedding model at its pinned revision (~1.2 GB) into HF_HOME. Run once when the
image is built (Dockerfile), so a Cloud Run cold start never waits on Hugging Face.
"""

from huggingface_hub import snapshot_download
from main import MODEL, MODEL_REVISION

snapshot_download(MODEL, revision=MODEL_REVISION)
