FROM node:22-slim AS builder

WORKDIR /app

COPY package*.json ./
# The cache keeps what a slow connection already downloaded, so a second try goes on from there.
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund --fetch-retries=5 --fetch-timeout=120000 --maxsockets=4

COPY . .

# Only needed when the API has another address than the console. Include /api, for example https://api.example.com/api
ARG VITE_API_URL=
ENV VITE_API_URL=${VITE_API_URL}

RUN npm run build

FROM nginx:alpine

COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
