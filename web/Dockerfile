FROM node:24.21.0-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.31.10-alpine
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /web/dist /usr/share/nginx/html
ENV NGINX_ENVSUBST_FILTER="^TELEMETRY_MAX_BODY_BYTES$" TELEMETRY_MAX_BODY_BYTES=1048576
EXPOSE 8080
