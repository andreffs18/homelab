#!/bin/sh
# Runs in the `pull-models` init container, before the Ollama server container starts.
# Pulls every model listed in models.txt that is not on the volume yet, and removes the ones that are
# on the volume but no longer listed.
# Logs: kubectl -n ollama logs deploy/ollama -c pull-models

set -u

log() { echo "$(date -u +%H:%M:%S) $*"; }

log "starting temporary ollama server"
ollama serve > /tmp/serve.log 2>&1 &
SERVER_PID=$!

until ollama list > /dev/null 2>&1; do
  if ! kill -0 "$SERVER_PID" 2> /dev/null; then
    log "ollama server died, its log:"
    cat /tmp/serve.log
    exit 1
  fi
  sleep 1
done
log "server is up"

failed=""
wanted=/tmp/wanted.txt
: > "$wanted"
while read -r model; do
  case "$model" in "" | "#"*) continue ;; esac
  case "$model" in *:*) name="$model" ;; *) name="$model:latest" ;; esac
  echo "$name" >> "$wanted"

  if ollama list | tail -n +2 | cut -d' ' -f1 | grep -qxF "$name"; then
    log "skip $name (already on the volume)"
  else
    log "pulling $name"
    if ollama pull "$model"; then
      log "pulled $name"
    else
      log "FAILED $name"
      failed="$failed $name"
    fi
  fi
done < /config/models.txt

# Remove models that are on the volume but no longer in models.txt.
# Skipped when models.txt has no models, so an empty or broken file never wipes the volume.
if [ -s "$wanted" ]; then
  for name in $(ollama list | tail -n +2 | cut -d' ' -f1); do
    if ! grep -qxF "$name" "$wanted"; then
      log "removing $name (not in models.txt)"
      ollama rm "$name" || log "FAILED to remove $name"
    fi
  done
else
  log "models.txt has no models, skipping removal"
fi

log "models on the volume:"
ollama list

# Stop the temporary server. `kill` is denied inside this container (probably AppArmor: signal 0 works but SIGTERM is refused,
# even as root), and a `wait` on it would hang the init container forever. So the kill is best effort and
# there is no wait: when this script exits the container is torn down and the kernel stops the server.
kill "$SERVER_PID" 2> /dev/null || log "could not stop the temporary server, the container exit will"

if [ -n "$failed" ]; then
  log "failed to pull:$failed"
  exit 1
fi
log "all models present"
