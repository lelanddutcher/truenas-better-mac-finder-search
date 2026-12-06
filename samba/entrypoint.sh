#!/bin/sh
# Builds smb.conf for the read-only test server.
# SHARES="name:/path name2:/path2"; SMB_USER / SMB_PASS from the env file; ES_* tunables.
set -eu
: "${SHARES:?}" "${SMB_USER:?}" "${SMB_PASS:?}"
ES_HOST="${ES_HOST:-elasticsearch}"; ES_PORT="${ES_PORT:-9200}"; ES_INDEX="${ES_INDEX:-files}"
ES_MAX_RESULTS="${ES_MAX_RESULTS:-100}"
ES_DEFAULT_FIELDS="${ES_DEFAULT_FIELDS:-\"file.filename\", \"file.filename.fulltext\"}"
LOG_LEVEL="${LOG_LEVEL:-1}"
MAPLINE=""; [ -n "${ES_MAPPINGS:-}" ] && MAPLINE="  elasticsearch:mappings = ${ES_MAPPINGS}"
{
cat <<CONF
[global]
  server role = standalone server
  server string = finder-search test
  netbios name = FSEARCHTEST
  map to guest = never
  log file = /var/log/samba/log.%m
  log level = ${LOG_LEVEL}
  server min protocol = SMB2_10
  # NEVER add nfs4acl_xattr here: it judges TrueNAS's NFSv4 ACL blobs invalid and tries to delete them.
  vfs objects = fruit streams_xattr
  fruit:metadata = stream
  fruit:model = MacSamba
  fruit:nfs_aces = no
  rpc_server:mdssvc = embedded
  spotlight backend = elasticsearch
  elasticsearch:address = ${ES_HOST}
  elasticsearch:port = ${ES_PORT}
  elasticsearch:index = ${ES_INDEX}
  elasticsearch:max results = ${ES_MAX_RESULTS}
  elasticsearch:ignore unknown attribute = yes
  elasticsearch:ignore unknown type = yes
  elasticsearch:default_fields = ${ES_DEFAULT_FIELDS}
${MAPLINE}
CONF
for s in $SHARES; do
  # name:path or name:path:nfs4. Debian Samba cannot read TrueNAS NFSv4 ACLs, so on nfs4 shares the test user is
  # an admin user (permission filtering is TrueNAS Samba's job; it is tested here on the POSIX-ACL shares).
  name="${s%%:*}"; rest="${s#*:}"; path="${rest%%:*}"; flag=""; [ "$rest" != "$path" ] && flag="${rest#*:}"
  cat <<CONF
[${name}]
  path = ${path}
  read only = yes
  browseable = yes
  valid users = ${SMB_USER}
  spotlight = $([ "$flag" = off ] && echo no || echo yes)
CONF
  [ "$flag" = nfs4 ] && echo "  valid users = ${SMB_USER} fsadmin"
done
} > /etc/samba/smb.conf
# Mirror a real NAS user's uid and groups (SMB_UID, SMB_GIDS) so results are permission-filtered as for that user.
if ! id "$SMB_USER" >/dev/null 2>&1; then
  if [ -n "${SMB_UID:-}" ]; then
    getent group "$SMB_UID" >/dev/null || groupadd -g "$SMB_UID" "g$SMB_UID"
    useradd -M -s /usr/sbin/nologin -u "$SMB_UID" -g "$SMB_UID" "$SMB_USER"
    for g in ${SMB_GIDS:-}; do getent group "$g" >/dev/null || groupadd -g "$g" "g$g"; usermod -aG "$(getent group "$g" | cut -d: -f1)" "$SMB_USER"; done
  else
    useradd -M -s /usr/sbin/nologin "$SMB_USER"
  fi
fi
printf '%s\n%s\n' "$SMB_PASS" "$SMB_PASS" | smbpasswd -s -a "$SMB_USER" >/dev/null
# Test-only account mapped to uid 0, valid only on nfs4 shares (Debian Samba cannot evaluate TrueNAS NFSv4 ACLs,
# and the search service checks each hit as the caller's uid). All shares are mounted read-only.
id fsadmin >/dev/null 2>&1 || useradd -M -o -u 0 -g 0 -s /usr/sbin/nologin fsadmin
printf '%s\n%s\n' "$SMB_PASS" "$SMB_PASS" | smbpasswd -s -a fsadmin >/dev/null
testparm -s /etc/samba/smb.conf 2>/dev/null | grep -E "spotlight|elasticsearch|mdssvc|^\[" || true
exec smbd --foreground --no-process-group --debug-stdout
