# embed

An HTTP service that turns texts into vectors with Qwen3-Embedding-0.6B. It runs on Cloud Run with one NVIDIA L4 in us-east4 (the only region where the project has GPU quota), so a day of chunks (2.8M tokens on 2026-10-09) embeds in minutes instead of ~2 h on CPU. The same image runs locally on CPU, for tests and the fallback.

**Status:** works locally on CPU (vectors identical to `index`'s CPU path); not deployed yet.

## API

| Request | Response |
|---|---|
| `GET /health` | `status`, `model`, `model_revision`, `device`, `dtype`, `cuda`, `gpu`, `git_commit` |
| `POST /embed` | `{"texts": [...], "kind": "document" \| "query"}` (1–256 texts) → `{"vectors": [[...], ...]}`, 1024 normalized floats each |

## Run

```bash
cd src/embed && uv run pytest                    # tests
cd src/embed && uv run python main.py          # locally on CPU, port 8080 (or $PORT)
```

## Plan

1. ✅ **Model:** load once at startup, the same pinned revision as `index`; cuda + bfloat16 when a GPU is present, cpu + float32 otherwise.
2. ✅ **`POST /embed`:** normalized vectors; length-sorted batches; Qwen3's query prompt for `kind: "query"` only.
3. ✅ **`/health`** reports model, revision, dtype, device and `GIT_COMMIT`, which `index` writes to its manifest.
4. ✅ **Image:** model weights downloaded at build time (no 1.2 GB fetch per cold start).
5. **`index`:** with `EMBED_URL` set, send batches to this service; without it, embed on CPU as now.
6. **Compose:** an `embed` service for local runs on CPU; `make test` line.
7. **Cloud Run (needs GCP roles):** 1 L4, no zonal redundancy, `max-instances=1`, scale to zero, private (invoker role only).

## Open checks

- **CUDA version:** the default Linux torch 2.14.1 wheel targets CUDA 13, which needs a recent NVIDIA driver. Check Cloud Run's L4 driver version; if it's older, pin a CUDA 12 torch wheel.
- **Image architecture:** Cloud Run needs `linux/amd64`, the Mac is ARM. Build the cloud image with Cloud Build or `docker buildx --platform linux/amd64`.
- **Authentication:** Cloud Run wants an identity token. `embed-invoker.json` gives one directly; with a personal login, use `gcloud auth print-identity-token`. Pick one for `index` and the API.
- **bf16 vs float32:** check how close the GPU's vectors are to CPU ones before mixing them in one index.
