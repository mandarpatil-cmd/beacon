# syntax=docker/dockerfile:1
# Built from the repository root (compose sets the context) so the demo site can be copied too.

FROM node:22.23.5-alpine AS build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM nginx:1.30.8-alpine AS runtime
COPY web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/dist /usr/share/nginx/html
COPY demo/ /usr/share/nginx/html/demo/
EXPOSE 8080
