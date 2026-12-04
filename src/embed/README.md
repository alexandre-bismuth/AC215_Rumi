# embed

An HTTP service that turns texts into vectors with Qwen3-Embedding-0.6B, or a fine-tuned version of it ([below](#serve-a-fine-tuned-model)). It runs on Cloud Run with one NVIDIA L4 in us-east4 (the only region where the project has GPU quota), so a day of chunks (2.8M tokens on 2026-10-09) embeds in minutes instead of ~2 h on CPU. The same image runs locally on CPU, for tests and the fallback.

**Status:** deployed on Cloud Run (`embed`, us-east4, private). `index` calls it to embed each day's chunks, and the API's `/search` to embed each question.

## API

| Request | Response |
|---|---|
| `GET /health` | `status`, `model`, `model_revision`, `device`, `dtype`, `cuda`, `gpu`, `git_commit` |
| `POST /embed` | `{"texts": [...], "kind": "document" \| "profile"}` (1–256 texts) → `{"vectors": [[...], ...]}`, 1024 normalized floats each |

## Run

```bash
cd src/embed && uv run pytest                    # tests
cd src/embed && uv run python main.py          # locally on CPU, port 8080 (or $PORT)
```

## Deploy to Cloud Run

**Automatic:** a push to `main` that changes `src/embed/` builds and deploys it once CI passes, then calls its `/health` ([`deploy-embed.yml`](../../.github/workflows/deploy-embed.yml), also runnable from the Actions tab). GitHub signs in as `github-deploy` through Workload Identity Federation: no key file.

**Its account:** `embed` runs as `rumi-embed`, which has no roles: it reads nothing from GCP. A project owner creates it once with [`service_account.sh`](service_account.sh); until then, the deploy keeps the account `embed` has.

**By hand** (roles `run.developer`, `artifactregistry.writer` and `iam.serviceAccountUser` on `rumi-ac215`), from the repo root:

```bash
gcloud auth configure-docker us-east4-docker.pkg.dev   # once: lets Docker push to the registry
SHA=$(git rev-parse --short HEAD)
IMG=us-east4-docker.pkg.dev/rumi-ac215/rumi/embed
# Cloud Run runs linux/amd64; on an ARM Mac, buildx emulates it (~20 min, ~4 GB to push).
docker buildx build --platform linux/amd64 -f src/embed/Dockerfile \
  --build-arg GIT_COMMIT=$SHA -t $IMG:$SHA --provenance=false --push src
gcloud run deploy embed --image $IMG:$SHA --region us-east4 \
  --service-account rumi-embed@rumi-ac215.iam.gserviceaccount.com \
  --gpu 1 --gpu-type nvidia-l4 --no-gpu-zonal-redundancy \
  --cpu 4 --memory 16Gi --max-instances 3 --min-instances 0 --no-cpu-throttling \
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
| 1 L4 per instance, no zonal redundancy | Quota of 3 L4s in us-east4; cheaper per GPU-second |
| 4 vCPU, 16 GiB | The minimum Cloud Run allows with an L4 |
| `--max-instances 3` | Live queries don't wait behind the day's batches. `index` sends one batch at a time, so a day isn't faster yet |
| `--min-instances 0` | Scales to zero when idle: billed only while it runs. Set 1 only for a live demo (billed the whole time) |
| `--no-cpu-throttling` | Required with a GPU (instance-based billing) |
| `--no-allow-unauthenticated` | Private: only accounts with the invoker role can call it |
| `--service-account rumi-embed@…` | No roles, instead of the default account's Editor role |

## Serve a fine-tuned model

`embed` serves the model its image was built with: `EMBED_MODEL` and `EMBED_MODEL_REVISION`, by default the base model at its pinned revision. `/health` reports both. `index` reads the same two settings and stops if `embed` serves another model, or if the database's vectors come from another model, so the database never mixes vectors from two models.

To serve the champion ([`src/pipeline/`](../pipeline/README.md)), from the repo root:

1. Copy it into the build folder (git ignores it):
   ```bash
   gcloud storage cp -r gs://rumi-ac215-ml/models/<run_id>/model src/embed/
   ```
2. Build and deploy by hand as above, adding `--build-arg EMBED_MODEL=/app/embed/model --build-arg EMBED_MODEL_REVISION=<run_id>` to the build and `--no-traffic --tag next` to the deploy. The new revision gets its own address (`https://next---embed-924630456969.us-east4.run.app`); live searches stay on the old one. The automatic deploy builds the base model.
3. Re-embed the corpus through `next`, beside the live vectors, then switch ([`index`'s README](../index/README.md#changing-the-model)), moving `embed`'s traffic at the same time:
   ```bash
   gcloud run services update-traffic embed --region us-east4 --to-tags next=100
   ```
4. Give `index` the same two settings, `EMBED_MODEL=/app/embed/model` and `EMBED_MODEL_REVISION=<run_id>`: in `.env` for runs by hand, and as the repository variables of the same names for the daily job ([`src/daily_run/jobs.py`](../daily_run/jobs.py)).
5. Give the API the same two settings (`deploy-app.yml`): it recomputes the profile vectors it stored with another model.

To go back: move the traffic back (`--to-revisions <old revision>=100`), run `index --switch` again (until the next daily load: [`index`'s README](../index/README.md#changing-the-model)), and remove the two settings.

## Measured

Sent from a laptop as 256-text requests. The speed and batch-size rows were measured on 2026-10-18, on 1,438 chunks (386k tokens) of 20 papers:

| | Result |
|---|---|
| `/health` on the L4 | `cuda`, `bfloat16`, CUDA 13.0, `NVIDIA L4` |
| Speed, batch size 16 | **12,300–13,800 tokens/s** (~35x the M1 CPU's 350); ~4.5 s of GPU time per 256 chunks, so the network adds little |
| Batch size 32 / 64 | 7,100 / 10,500 tokens/s: slower, so 16 is kept |
| Whole day (2.8M tokens, 10,197 chunks), sent by `index` | 206 s (13,800 tokens/s) on 2026-10-18; 458 s (6,200 tokens/s) in the [run of 2026-10-19](../../docs/pipeline-run/), where 9 of the 40 requests took 16–40 s instead of ~7 s; 190 s (14,069 tokens/s) for the 2.67M tokens of the rerun on 2026-10-20 |
| Start after scaling to zero | 41–47 s before `/health` answers |
| Model load at startup | 3–4 s (weights are in the image) |
| GPU (bf16) vs CPU (float32) vectors, 64 chunks | cosine ≥ 0.998 (median 0.9998); each chunk's 5 nearest neighbours 98% the same |

## Next

- **Chunking comparison:** one of the options being compared cuts chunks of up to 1,024 tokens, so testing it needs `MAX_TOKENS` raised from 512.
