FROM node:22-bookworm-slim AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends chromium fonts-liberation && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=build /app /app
ENV CHROMIUM_PATH=/usr/bin/chromium HOME=/tmp
USER node
EXPOSE 8080
CMD ["node", "server.js"]
