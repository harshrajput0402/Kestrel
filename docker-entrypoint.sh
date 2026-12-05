#!/bin/sh
# Render mounts persistent disks as root-owned. Fix ownership, then drop to the unprivileged user.
set -e
mkdir -p /app/output
chown -R app:app /app/output 2>/dev/null || true
exec setpriv --reuid=app --regid=app --init-groups "$@"
