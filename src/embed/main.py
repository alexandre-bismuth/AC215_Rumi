"""embed: an HTTP service that turns texts into vectors with Qwen3-Embedding-0.6B, or a fine-tuned
version of it.

Runs on Cloud Run with one NVIDIA L4 in us-east4, or locally on CPU for tests and the
fallback. index sends it the day's chunks in batches; the API sends it each user's profile.

    GET  /health -> the model, revision, device and dtype in use
    POST /embed  -> {"texts": [...], "kind": "document" | "profile"} -> {"vectors": [[...], ...]}
"""

import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from typing import Literal

import torch
from fastapi import FastAPI
from pydantic import BaseModel, Field
from sentence_transformers import SentenceTransformer

log = logging.getLogger("embed")

# The model served, set when the image is built (Dockerfile): a Hugging Face id at a pinned
# revision, or a fine-tuned model's folder in the image with the id of the run that trained it
# (README, "Serve a fine-tuned model"). index checks /health against its own copy of these two.
BASE_MODEL = "Qwen/Qwen3-Embedding-0.6B"
BASE_REVISION = "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
MODEL = os.environ.get("EMBED_MODEL") or BASE_MODEL  # unset or empty: the base model
MODEL_REVISION = os.environ.get("EMBED_MODEL_REVISION") or BASE_REVISION
MAX_TOKENS = 512  # chunks are cut at 512 tokens of this model's tokenizer (Papers)
BATCH_SIZE = int(os.environ.get("EMBED_BATCH_SIZE", "16"))  # to tune on the L4
MAX_TEXTS = 256  # per request: 256 vectors are ~5 MB of JSON, well under Cloud Run's 32 MB
# The instruction put before a profile: the text src/train/train.py trains with (PROFILE_PROMPT;
# a test checks they match). Fine-tuned models save it as their "profile" prompt; the base model
# has none, so load_model adds it.
PROFILE_PROMPT = (
    "Instruct: Given a researcher's profile, retrieve papers they would want to read\nQuery: "
)

model = None  # loaded once at startup (lifespan), replaced by a stub in tests
device = "cuda" if torch.cuda.is_available() else "cpu"
# bfloat16 on the GPU (the L4 supports it, the model is saved in it). float32 on CPU: most CPUs
# have no bfloat16 support, and PyTorch's fallback was ~500x slower in index's tests.
dtype = torch.bfloat16 if device == "cuda" else torch.float32
lock = threading.Lock()  # one encode at a time: requests share the single GPU


def load_model() -> SentenceTransformer:
    start = time.perf_counter()
    loaded = SentenceTransformer(
        MODEL, revision=MODEL_REVISION, device=device, model_kwargs={"dtype": dtype}
    )
    loaded.max_seq_length = MAX_TOKENS
    loaded.prompts.setdefault("profile", PROFILE_PROMPT)
    log.info("loaded %s on %s (%s) in %.0f s", MODEL, device, dtype, time.perf_counter() - start)
    return loaded


@asynccontextmanager
async def lifespan(app: FastAPI):
    global model
    if model is None:
        model = load_model()
    yield


app = FastAPI(title="embed", lifespan=lifespan)


class EmbedRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=MAX_TEXTS)
    # Documents are embedded as they are; profiles get the instruction training used.
    kind: Literal["document", "profile"] = "document"


class EmbedResponse(BaseModel):
    vectors: list[list[float]]


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "model": MODEL,
        "model_revision": MODEL_REVISION,
        "device": device,
        "dtype": str(dtype).removeprefix("torch."),
        "cuda": torch.version.cuda,  # the CUDA version torch was built for; None on CPU builds
        "gpu": torch.cuda.get_device_name() if device == "cuda" else None,
        "git_commit": os.environ.get("GIT_COMMIT", "unknown"),
    }


@app.post("/embed")
def embed(request: EmbedRequest) -> EmbedResponse:
    # sentence-transformers sorts the texts by length before batching, so padding stays small.
    start = time.perf_counter()
    with lock:
        vectors = model.encode(
            request.texts,
            prompt_name="profile" if request.kind == "profile" else None,
            batch_size=BATCH_SIZE,
            normalize_embeddings=True,  # unit length, so cosine distance = 1 - dot product
            show_progress_bar=False,  # one log line per request instead (below)
        )
    log.info("embedded %d texts (%s) in %.2f s", len(request.texts), request.kind,
             time.perf_counter() - start)  # fmt: skip
    return EmbedResponse(vectors=vectors.tolist())


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
