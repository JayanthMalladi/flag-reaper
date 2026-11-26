#!/bin/sh
# Shared entrypoint for the reaper + demo-app containers.
#
# Reads the project .env (bind-mounted at /app/.env, created by the `seed`
# service on first run) and exports ONLY the keys not already set in the
# environment. Precedence: compose-provided env vars (in-network URLs like
# FLAGSMITH_URL=http://flagsmith:8000) WIN; .env fills the gaps it owns —
# the secret API keys and admin creds that only the seed/bootstrap produces.
# A missing .env (very first startup, before seed has run) is a no-op.
#
# Pure POSIX sh (dash/ash): both python:3.12-slim (/bin/sh = dash) and
# node:22-alpine (/bin/sh = busybox ash) accept this. An earlier revision used
# the dash-unsupported ${!key} indirect expansion and crash-looped on both.
#
# This lives OUTSIDE the demo-app source tree, so it adds zero code references
# to any flag — the reaper's classification of the 6 seeded flags is untouched.
if [ -f /app/.env ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      ''|\#*) continue ;;
      *=*)
        key=${line%%=*}; val=${line#*=}
        # strip matching surrounding quotes from the value
        case "$val" in
          \"*\") val=${val#\"}; val=${val%\"} ;;
          \'*\') val=${val#\'}; val=${val%\'} ;;
        esac
        # Export only when the key is NOT already set in the environment
        # (compose-provided vars win; .env fills the unset API-key gaps).
        # POSIX-safe "is it set?" test via eval — dash has no ${!key}:
        eval "_frset=\${$key+x}"
        if [ -z "$_frset" ]; then
          export "$key=$val"
        fi
        ;;
    esac
  done < /app/.env
fi
exec "$@"
