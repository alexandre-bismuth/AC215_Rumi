"""Download the embedding model's tokenizer at its pinned revision, into the image (Dockerfile),
so runs need no network for it."""

from chunking import EMBEDDING_MODEL, EMBEDDING_REVISION
from huggingface_hub import hf_hub_download

hf_hub_download(EMBEDDING_MODEL, "tokenizer.json", revision=EMBEDDING_REVISION)
