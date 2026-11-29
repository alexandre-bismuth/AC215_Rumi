# The database of the kind cluster: the same Postgres + pgvector image as docker-compose.yml, with
# make app's example day inside (the 112 papers of 2026-10-09, already embedded). Postgres loads it
# when the database is first created, as make app does from a mounted folder.
# Built by scripts/deploy.sh from data/example-day/, which make setup downloads and checks:
#   docker build -f src/deployment/db/Dockerfile -t rumi-db:local data/example-day
FROM pgvector/pgvector:0.8.5-pg17
COPY *.sql.gz /docker-entrypoint-initdb.d/
