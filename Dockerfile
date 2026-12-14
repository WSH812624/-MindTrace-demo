# syntax=docker/dockerfile:1
FROM node:24-bookworm-slim AS node
FROM python:3.14-slim-bookworm
COPY --from=node /usr/local/bin/node /usr/local/bin/node
WORKDIR /opt/mindtrace
COPY portable/requirements.lock.txt portable/requirements.lock.txt
RUN python -m pip install --no-cache-dir -r portable/requirements.lock.txt
COPY . .
# Full desktop manifest includes documentation. Docker build uses only explicitly whitelisted runtime files;
# make a separate manifest in the fresh image, never replace the source release manifest.
RUN python -B portable/integrity.py create && node portable/launch.mjs --demo --check
RUN mkdir -p /opt/mindtrace/workdata && chown 65532:65532 /opt/mindtrace/workdata
USER 65532:65532
# Linux host networking keeps both listeners on loopback. Do not publish to public interfaces.
CMD ["node","portable/launch.mjs","--demo","--budget","12"]
