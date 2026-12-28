#!/bin/sh
# Runs in the `pull-models` init container, before the Ollama server container starts.
# Makes the models on the volume match models.txt: pulls the missing ones, removes the unlisted ones.
# Logs: kubectl -n ollama logs deploy/ollama -c pull-models

set -u

# The temporary server is never stopped: the kernel stops it when this container exits.
# (`kill` is denied in here, probably by AppArmor, and a `wait` on it would hang forever.)
ollama serve > /tmp/serve.log 2>&1 &
until ollama list > /dev/null 2>&1; do sleep 1; done

# Names from models.txt without comments and blank lines; a name without a tag means :latest.
wanted=$(grep -v -e '^#' -e '^$' /config/models.txt | sed '/:/!s/$/:latest/')
installed=$(ollama list | tail -n +2 | cut -d' ' -f1)
failed=0

for model in $wanted; do
  if echo "$installed" | grep -qxF "$model"; then
    echo "skip $model (already on the volume)"
  else
    echo "pulling $model"
    ollama pull "$model" || { echo "FAILED $model"; failed=1; }
  fi
done

# Skipped when models.txt is empty, so a broken file never wipes the volume.
if [ -n "$wanted" ]; then
  for model in $installed; do
    echo "$wanted" | grep -qxF "$model" || { echo "removing $model (not in models.txt)"; ollama rm "$model"; }
  done
fi

echo "models on the volume:"
ollama list
exit "$failed"
