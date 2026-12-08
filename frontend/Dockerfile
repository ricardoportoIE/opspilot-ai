FROM node:24-alpine AS build
WORKDIR /app
RUN chown node:node /app
COPY --chown=node:node package.json package-lock.json ./
USER node
RUN npm ci
COPY --chown=node:node . .
RUN npm run build

FROM nginx/nginx-unprivileged:1.31.10-alpine@sha256:0b6e0a5899ea3f5f9cb08ffa346501ffce05bc2e7b88f45e1289386667eaaf97
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
