# Test Samba: same 4.22 series as TrueNAS 25.10 (4.22.10), built with the Spotlight Elasticsearch backend.
FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends samba samba-vfs-modules smbclient tini \
 && rm -rf /var/lib/apt/lists/*
COPY entrypoint.sh /entrypoint.sh
RUN chmod 755 /entrypoint.sh
ENTRYPOINT ["/usr/bin/tini", "--", "/entrypoint.sh"]
