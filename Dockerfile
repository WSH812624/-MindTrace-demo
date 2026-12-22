# syntax=docker/dockerfile:1
FROM node:24-bookworm-slim AS node
FROM python:3.12-slim-bookworm AS jiuwenpython
FROM python:3.14-slim-bookworm
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=jiuwenpython /usr/local /opt/jiuwen-python
ENV MT_ECO_PYTHON=/opt/jiuwen-python/bin/python3.12
RUN printf "/opt/jiuwen-python/lib\n" > /etc/ld.so.conf.d/mindtrace-eco.conf && ldconfig
WORKDIR /opt/mindtrace
COPY portable/requirements.lock.txt portable/requirements.lock.txt
RUN python -m pip install --no-cache-dir -r portable/requirements.lock.txt
COPY . .
# Full desktop manifest includes documentation. Docker build uses only explicitly whitelisted runtime files;
# make a separate manifest in the fresh image, never replace the source release manifest.
# --check alone does not start the bridge. Verify its import and the isolated guard dependencies.
RUN python -B -c "import sys; sys.path.insert(0, 'runtime'); from src import eco_rag_gate" \
    && "$MT_ECO_PYTHON" -I -S -B -c "import sys; assert sys.version_info[:2] == (3, 12)" \
    && test -s portable/eco/permission_worker.py \
    && test -s portable/eco/openjiuwen-0.1.22-py3-none-any.whl \
    && test -s portable/eco/pyyaml-6.0.3-pure.zip
RUN python -B portable/integrity.py create && node portable/launch.mjs --demo --check
RUN mkdir -p /opt/mindtrace/workdata && chown 65532:65532 /opt/mindtrace/workdata
USER 65532:65532
ENV MT_WEB_HOST=0.0.0.0
EXPOSE 50980
# Use -p 127.0.0.1:50980:50980 for local-only access on Windows/macOS/Linux Docker.
CMD ["node","portable/launch.mjs","--demo"]
