#!/bin/sh
# Adds gameplay plugins to the server's plugin folder on the volume (the image's plugin repository,
# which server-1.8/plugins points to). Versions are the ones that run on Paper 1.8.8. Existing jars
# are kept, so it only downloads what is missing.
set -eu

# The image only initializes an EMPTY volume, so on the very first start there is nothing to add
# to yet. Restart the pod once after the first start to install the plugins.
if [ ! -f /data/script/start_server.sh ]; then
  echo "Volume not initialized yet, skipping. Restart the pod after the first start."
  exit 0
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

# Dynmap only listens on the pod's loopback address by default, so the ingress cannot reach it (502).
# 0.0.0.0 means every interface of this pod (not the pod's IP, which changes on every restart); who can
# reach it is decided by the Service. The file only exists after Dynmap has run once.
dynmap_config="$enabled/dynmap/configuration.txt"
if [ -f "$dynmap_config" ]; then
  sed -i -E 's/^#? *webserver-bindaddress:.*/webserver-bindaddress: 0.0.0.0/' "$dynmap_config"
  echo "Dynmap: $(grep -E '^webserver-bindaddress:' "$dynmap_config")"
else
  echo "Dynmap config not created yet, skipping. Restart the pod once after the first start."
fi

ls -lh "$enabled"/*.jar
