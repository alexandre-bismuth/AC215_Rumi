# Rumi frontend: a Next.js app served on port 3000.
# Two stages: "build" installs everything and compiles the app;
# the final image only contains the compiled server, so it stays small.

# ---- Stage 1: build ----
FROM node:22-bookworm-slim AS build
WORKDIR /app

# Install dependencies first (cached unless package*.json change).
COPY package.json package-lock.json ./
RUN npm ci

# Copy the source and compile it (creates .next/standalone and .next/static).
COPY . .
RUN npm run build

# ---- Stage 2: run ----
FROM node:22-bookworm-slim
WORKDIR /app
ENV NODE_ENV=production \
    PORT=3000 \
    HOSTNAME=0.0.0.0 \
    NEXT_TELEMETRY_DISABLED=1

# The standalone server plus the static files it serves.
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static

# Run as the image's built-in non-root user.
USER node
EXPOSE 3000
CMD ["node", "server.js"]
