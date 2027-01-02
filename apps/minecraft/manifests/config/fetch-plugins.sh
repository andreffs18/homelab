#!/bin/sh
# Prepares the volume before Paper starts:
#  1. installs worlds that were uploaded while the server was running,
#  2. adds gameplay plugins to the server's plugin folder (the image's plugin repository, which
#     server-1.8/plugins points to). Versions are the ones that run on Paper 1.8.8. Existing jars are
#     kept, so it only downloads what is missing.
set -eu

# The image only initializes an EMPTY volume, so on the very first start there is nothing to add
# to yet. Restart the pod once after the first start to install the plugins.
if [ ! -f /data/script/start_server.sh ]; then
  echo "Volume not initialized yet, skipping. Restart the pod after the first start."
  exit 0
fi

# Worlds uploaded by scripts/minecraft-upload-world.sh wait in /data/incoming while the server runs.
# They are swapped in here, before Paper starts, so the running server never sees half-copied files.
# The old worlds go to /data/world-backups/<date>. server.properties.set holds lines like gamemode=1.
incoming=/data/incoming
server_dir=/data/server-1.8
if [ -d "$incoming/world" ]; then
  backup="/data/world-backups/$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$backup"
  for w in world world_nether world_the_end; do
    [ -d "$server_dir/$w" ] && mv "$server_dir/$w" "$backup/$w"
    [ -d "$incoming/$w" ] && mv "$incoming/$w" "$server_dir/$w"
  done
  if [ -f "$incoming/server.properties.set" ]; then
    while IFS='=' read -r key value; do
      [ -n "$key" ] || continue
      # drop the old line and add the new one (no sed -i, so it behaves the same everywhere)
      grep -v "^$key=" "$server_dir/server.properties" > "$server_dir/server.properties.new" || true
      echo "$key=$value" >> "$server_dir/server.properties.new"
      mv "$server_dir/server.properties.new" "$server_dir/server.properties"
    done < "$incoming/server.properties.set"
  fi
  rm -rf "$incoming"
  echo "Installed the uploaded worlds, the old ones are in $backup"
fi

enabled=/data/server-data/plugins-1.8/enabled
disabled=/data/server-data/plugins-1.8/disabled

# fetch <file name> <url>
fetch() {
  if [ -f "$enabled/$1" ]; then
    echo "Already there: $1"
  else
    echo "Downloading $1"
    curl -fSL --progress-bar -o "$enabled/$1.part" "$2"
    mv "$enabled/$1.part" "$enabled/$1"
  fi
}

# EssentialsX: homes, tpa, warps, spawn, kits, economy, chat formatting
essx=https://github.com/EssentialsX/Essentials/releases/download/2.19.7
fetch EssentialsX.jar "$essx/EssentialsX-2.19.7.jar"
fetch EssentialsXChat.jar "$essx/EssentialsXChat-2.19.7.jar"
fetch EssentialsXSpawn.jar "$essx/EssentialsXSpawn-2.19.7.jar"

# Vault: lets plugins share the economy. WorldGuard: region protection against griefing.
fetch Vault.jar https://github.com/MilkBowl/Vault/releases/download/1.7.3/Vault.jar
fetch WorldGuard.jar https://maven.enginehub.org/repo/com/sk89q/worldguard/6.1/worldguard-6.1.jar

# Plan: player analytics dashboard (TPS, CPU, RAM, sessions), served on port 8804.
fetch Plan.jar https://github.com/plan-player-analytics/Plan/releases/download/5.6.2965/Plan-5.6-build-2965.jar

# EssentialsX already has /home and /tpa, so turn off the simple versions that clash with it.
for jar in SimpleHomes.jar SimpleTpa.jar; do
  if [ -f "$enabled/$jar" ]; then
    echo "Disabling $jar (replaced by EssentialsX)"
    mv "$enabled/$jar" "$disabled/$jar"
  fi
done

# Plan names the server "Server 1" while ServerName is its default, "Plan". The name is part of the
# dashboard address (/server/<name>). The file only exists after Plan has run once.
plan_config="$enabled/Plan/config.yml"
if [ -f "$plan_config" ]; then
  sed -i -E 's/^( *ServerName:).*/\1 Minecraft/' "$plan_config"
  echo "Plan: $(grep -E '^ *ServerName:' "$plan_config")"
  # The dashboard is served under /plan (see ingress.yaml). Plan only rewrites the absolute /static, /manifest.json
  # and /v1 links of its page to /plan/... when the public address, with its path, is set as the alternative IP.
  # Without it the browser asks the game client at "/" for those files and the page stays blank.
  sed -i -E '/^ +Alternative_IP:/,/^ +Internal_IP:/{s|^( *Enabled:).*|\1 true|;s|^( *Address:).*|\1 minecraft.home.andreffs.com/plan|}' "$plan_config"
  echo "Plan: $(sed -n -E '/^ +Alternative_IP:/,/^ +Internal_IP:/p' "$plan_config" | grep -E 'Enabled:|Address:')"
else
  echo "Plan config not created yet, skipping. Restart the pod once after the first start."
fi

# The server list of the browser client (Multiplayer screen). Every server gets it, but only the one
# that serves the page (the main one) shows it. Browsers cache the page files for an hour.
cp /scripts/eaglercraft_opts.js /data/web-1.8/eaglercraft_opts.js
echo "Client options: server list updated"

ls -lh "$enabled"/*.jar
