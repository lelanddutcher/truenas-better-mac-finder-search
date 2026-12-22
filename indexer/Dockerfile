# Indexer: fs2es-indexer (GPL-3.0, github.com/Ellerhold/fs2es-indexer), pinned commit.
FROM python:3.12-slim-bookworm
ARG FS2ES_COMMIT=ad6a093
ARG ES_CLIENT="elasticsearch>=9,<10"
COPY patches /tmp/patches
RUN apt-get update && apt-get install -y --no-install-recommends git gcc libc6-dev \
 && git clone https://github.com/Ellerhold/fs2es-indexer.git /opt/fs2es-indexer \
 && git -C /opt/fs2es-indexer checkout "$FS2ES_COMMIT" \
 && cd /opt/fs2es-indexer && for p in /tmp/patches/*.patch; do git apply "$p"; done \
 && pip install --no-cache-dir "$ES_CLIENT" PyYAML pyfanotify==0.3.0 'pypdf>=6,<7' \
 && apt-get purge -y gcc libc6-dev git && apt-get autoremove -y && rm -rf /var/lib/apt/lists/* /opt/fs2es-indexer/.git
COPY gateway.py /opt/gateway.py
COPY VERSION /opt/fs2es-indexer/FINDER_SEARCH_VERSION
# A clone in a folder with inherited permissions can be private to root; the gateway does not run as root
RUN chmod 644 /opt/gateway.py /opt/fs2es-indexer/FINDER_SEARCH_VERSION
LABEL org.opencontainers.image.source="https://github.com/lelanddutcher/truenas-better-mac-finder-search"
LABEL org.opencontainers.image.licenses="GPL-3.0"
WORKDIR /opt/fs2es-indexer
ENTRYPOINT ["python", "/opt/fs2es-indexer/fs2es-indexer", "--config", "/etc/fs2es-indexer/config.yml"]
CMD ["daemon"]
