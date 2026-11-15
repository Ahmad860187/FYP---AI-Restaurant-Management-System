# Builds the staff and guest app once, then serves it with Caddy (ADR-0003, Proposed).
# Build context: frontend/ (see deploy/restaurant/compose.yml).
FROM node:24.22.0-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
ARG VITE_RESTAURANT_ID
ENV VITE_RESTAURANT_ID=${VITE_RESTAURANT_ID} \
    VITE_API_BASE_URL=/api/v1
RUN npm run build

FROM caddy:2.10.2-alpine

COPY --from=build /app/dist /srv
