FROM node:22.14.0-alpine3.21 AS build
WORKDIR /app
COPY apps/web/package.json ./
RUN npm install --no-audit --no-fund
COPY apps/web ./
ARG VITE_API_BASE_URL=http://localhost:8000
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL
RUN npm run build
FROM nginx:1.27.4-alpine3.21
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
