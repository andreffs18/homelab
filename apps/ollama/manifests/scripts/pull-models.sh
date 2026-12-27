#!/bin/sh
# Runs in the `pull-models` init container, before the Ollama server container starts.
# Pulls every model listed in models.txt that is not on the volume yet.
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
while read -r model; do
  case "$model" in "" | "#"*) continue ;; esac
  case "$model" in *:*) name="$model" ;; *) name="$model:latest" ;; esac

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

log "models on the volume:"
ollama list

kill "$SERVER_PID"
wait "$SERVER_PID" 2> /dev/null

if [ -n "$failed" ]; then
  log "failed to pull:$failed"
  exit 1
fi
log "all models present"
