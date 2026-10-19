# embed

An HTTP service that turns texts into vectors with Qwen3-Embedding-0.6B. It runs on Cloud Run with one NVIDIA L4 in us-east4 (the only region where the project has GPU quota), so a day of chunks (2.8M tokens on 2026-10-09) embeds in minutes instead of ~2 h on CPU. The same image runs locally on CPU, for tests and the fallback.

**Status:** deployed on Cloud Run (`embed`, us-east4, private). `index` doesn't call it yet.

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

## Deploy to Cloud Run

Needs the roles `run.developer`, `artifactregistry.writer` and `iam.serviceAccountUser` on `rumi-ac215`. From the repo root:

```bash
gcloud auth configure-docker us-east4-docker.pkg.dev   # once: lets Docker push to the registry
SHA=$(git rev-parse --short HEAD)
IMG=us-east4-docker.pkg.dev/rumi-ac215/rumi/embed
# Cloud Run runs linux/amd64; on an ARM Mac, buildx emulates it (~20 min, ~4 GB to push).
docker buildx build --platform linux/amd64 -f src/embed/Dockerfile \
  --build-arg GIT_COMMIT=$SHA -t $IMG:$SHA --provenance=false --push src
gcloud run deploy embed --image $IMG:$SHA --region us-east4 \
  --gpu 1 --gpu-type nvidia-l4 --no-gpu-zonal-redundancy \
  --cpu 4 --memory 16Gi --max-instances 1 --min-instances 0 --no-cpu-throttling \
  --concurrency 4 --timeout 600 --port 8080 --no-allow-unauthenticated \
  --set-env-vars EMBED_BATCH_SIZE=16
```

Call it with your own Google login (role `run.invoker`); without a token it answers 403:

```bash
curl -H "Authorization: Bearer $(gcloud auth print-identity-token)" \
  https://embed-924630456969.us-east4.run.app/health
```

| Setting | Why |
|---|---|
| 1 L4, no zonal redundancy | The project's only GPU quota; cheaper per GPU-second |
| 4 vCPU, 16 GiB | The minimum Cloud Run allows with an L4 |
| `--max-instances 1` | One GPU in total, so batches and queries share it |
| `--min-instances 0` | Scales to zero when idle: billed only while it runs. Set 1 only for a live demo (billed the whole time) |
| `--no-cpu-throttling` | Required with a GPU (instance-based billing) |
| `--no-allow-unauthenticated` | Private: only accounts with the invoker role can call it |

## Measured (2026-10-18)

On 1,438 chunks (386k tokens) of 20 papers, sent as 256-text requests from a laptop:

| | Result |
|---|---|
| `/health` on the L4 | `cuda`, `bfloat16`, CUDA 13.0, `NVIDIA L4` |
| Speed, batch size 16 | **12,300–13,800 tokens/s** (~35x the M1 CPU's 350); ~4.5 s of GPU time per 256 chunks, so the network adds little |
| Batch size 32 / 64 | 7,100 / 10,500 tokens/s: slower, so 16 is kept |
| Whole day (2.8M tokens, 10,197 chunks) | ~3.5–4 min (estimate from the speed above) |
| Model load at startup | 3–4 s (weights are in the image) |
| GPU (bf16) vs CPU (float32) vectors, 64 chunks | cosine ≥ 0.998 (median 0.9998); each chunk's 5 nearest neighbours 98% the same |

## Next

1. **`index`:** with `EMBED_URL` set, send 256-chunk requests to this service with an identity token, and write `/health`'s model, dtype and `git_commit` to the manifest; without it, embed on CPU as now.
2. **Compose:** pass `EMBED_URL` and credentials to `index`.
3. **Cold start:** measure the first request after the service has scaled to zero (image pull + model load).
