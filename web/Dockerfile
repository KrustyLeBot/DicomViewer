# --- stage 1: build the static app -------------------------------------------
FROM node:22-alpine AS build

# Path the app is served under. Empty = root.
# Set it (e.g. /dicomviewer) when a reverse proxy serves the app under a sub-path.
ARG BASE_PATH=""
ARG COMMIT_SHA=unknown
ARG VERSION=dev
ENV BASE_PATH=${BASE_PATH}

WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .
RUN npm run build && echo "${VERSION} ${COMMIT_SHA}" > dist/version.txt


# --- stage 2: static files behind unprivileged nginx -------------------------
FROM nginxinc/nginx-unprivileged:1.27-alpine

ARG COMMIT_SHA=unknown
ARG VERSION=dev
LABEL org.opencontainers.image.title="dicomviewer" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${COMMIT_SHA}"

COPY nginx/default.conf /etc/nginx/conf.d/default.conf
COPY nginx/security-headers.conf /etc/nginx/security-headers.conf
COPY --from=build /build/dist /usr/share/nginx/html

# The app never talks to a server: DICOM files are read and decoded in the
# browser, so this container only serves static files.
EXPOSE 8080
