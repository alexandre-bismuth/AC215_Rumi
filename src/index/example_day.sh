#!/bin/bash
# Builds the example day and uploads it to our public bucket. `make app` downloads it and db loads
# it into a new, empty database, so a fresh clone shows real papers without running the pipeline:
# the 112 papers, 9,749 chunks, their item vectors and 641 figures of 2026-10-09, with the vectors
# that `index` computed on the GPU, in half precision.
#
# Licences: a paper's metadata (title, abstract, authors) is free to share (arXiv's is CC0), but
# its text only under an open licence. So papers under CC BY 4.0, CC BY-SA 4.0 or CC Zero keep
# their text; for the others, a sentence replaces the text of each chunk, which keeps its vector,
# and their figures lose their captions (the images stay on arXiv, as in the app).
#
# Run from the repo root while db holds the day (make run, then docker compose up -d db):
#   bash src/index/example_day.sh
# then put the printed SHA-256 in the Makefile. A file is never replaced: bump the version to change
# it. v3: the layout with item vectors, vote passages and half-precision chunk vectors (v2's,
# upgraded by index).
set -euo pipefail

DAY=2026-10-09
FILE=$DAY-v3.sql.gz
OPEN_LICENCES="'CC BY 4.0', 'CC BY-SA 4.0', 'CC Zero'"
PLACEHOLDER="The text of this paper is not included in the example data, because its licence does \
not allow redistribution."

# 1. Copy the four tables and the view the API reads into a throwaway Postgres, so our own database is only read.
docker run -d --rm --name example-day -e POSTGRES_USER=rumi -e POSTGRES_HOST_AUTH_METHOD=trust \
  pgvector/pgvector:0.8.5-pg17
trap 'docker stop example-day' EXIT
until docker exec example-day pg_isready -U rumi -h localhost >/dev/null; do sleep 1; done
docker exec example-day psql -U rumi -c "CREATE EXTENSION vector"
docker compose exec -T db pg_dump -U rumi -t items -t chunks -t item_vectors -t figures \
  -t passages_since |
  docker exec -i example-day psql -q -U rumi -v ON_ERROR_STOP=1 >/dev/null

# 2. Keep only the day, and the text of papers under an open licence only. NOT IN the open ones,
# rather than IN the others, also covers the papers with no licence. A placeholder chunk has no
# prefix: re-embedding it embeds the placeholder alone.
docker exec example-day psql -U rumi -v ON_ERROR_STOP=1 -c "
  DELETE FROM items WHERE day <> '$DAY';
  UPDATE chunks SET text = '$PLACEHOLDER', prefix = NULL
  WHERE item_id NOT IN (SELECT item_id FROM items WHERE details->>'license' IN ($OPEN_LICENCES));
  UPDATE figures SET caption = NULL
  WHERE item_id NOT IN (SELECT item_id FROM items WHERE details->>'license' IN ($OPEN_LICENCES));
  SELECT count(*) AS figures, count(caption) AS with_caption FROM figures;
  SELECT details->>'license' AS license, count(DISTINCT item_id) AS papers,
         count(*) FILTER (WHERE text <> '$PLACEHOLDER') AS chunks_with_text, count(*) AS chunks
  FROM chunks JOIN items USING (item_id) GROUP BY 1 ORDER BY 2 DESC;"

# 3. Dump them, as SQL that Postgres runs when it creates the database (docker-compose.yml, db).
mkdir -p data/example-day
{
  echo "CREATE EXTENSION IF NOT EXISTS vector;"
  docker exec example-day pg_dump -U rumi --no-owner --no-privileges -t items -t chunks \
    -t item_vectors -t figures -t passages_since
} | gzip -9 > data/example-day/$FILE
ls -l data/example-day/$FILE
shasum -a 256 data/example-day/$FILE

# 4. Upload it, with our own Google login. ifGenerationMatch=0: fails if the file already exists.
curl -f -X POST --data-binary @data/example-day/$FILE -H "Content-Type: application/gzip" \
  -H "Authorization: Bearer $(gcloud auth application-default print-access-token)" \
  "https://storage.googleapis.com/upload/storage/v1/b/rumi-ac215-public/o?uploadType=media&ifGenerationMatch=0&name=example-day/$FILE"
