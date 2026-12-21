#!/bin/sh
# Run by the "custom-components-installer" init container of the home-assistant pod, on every start.
# Installs the custom components that live in the config volume (not part of the HA image).
# Each component writes a .installed_version marker in its folder. When the marker differs from the version
# below (or is missing, or the folder was deleted) the component is downloaded and replaced, so changing a
# version here and pushing upgrades it. The download happens before the old copy is removed, so a failed
# download leaves the current install untouched.
set -e
apk add --no-cache wget unzip tar > /dev/null 2>&1

HACS_VERSION=2.0.5
BILRESA_VERSION=0.5.0

# Install HACS
HACS_DIR=/config/custom_components/hacs
if [ "$(cat "$HACS_DIR/.installed_version" 2>/dev/null)" != "$HACS_VERSION" ]; then
  echo "Installing HACS $HACS_VERSION..."
  wget -qO /tmp/hacs.zip "https://github.com/hacs/integration/releases/download/$HACS_VERSION/hacs.zip"
  rm -rf "$HACS_DIR"
  mkdir -p "$HACS_DIR"
  unzip -q /tmp/hacs.zip -d "$HACS_DIR/"
  rm /tmp/hacs.zip
  echo "$HACS_VERSION" > "$HACS_DIR/.installed_version"
  echo "HACS installed"
fi

# Install IKEA Bilresa custom component (+ blueprints, if the release has any)
BILRESA_DIR=/config/custom_components/ikea_bilresa
if [ "$(cat "$BILRESA_DIR/.installed_version" 2>/dev/null)" != "$BILRESA_VERSION" ]; then
  echo "Installing IKEA Bilresa v$BILRESA_VERSION..."
  wget -qO /tmp/bilresa.tar.gz "https://github.com/Vituhlos/ha-ikea-bilresa/archive/refs/tags/v$BILRESA_VERSION.tar.gz"
  mkdir -p /tmp/bilresa
  tar -xzf /tmp/bilresa.tar.gz -C /tmp/bilresa --strip-components=1
  rm -rf "$BILRESA_DIR" /config/blueprints/automation/ikea_bilresa
  mkdir -p /config/custom_components
  cp -r /tmp/bilresa/custom_components/ikea_bilresa /config/custom_components/
  # Releases up to v0.5.0 ship no blueprints, so only copy them when the release has some
  if [ -d /tmp/bilresa/blueprints/automation/ikea_bilresa ]; then
    mkdir -p /config/blueprints/automation
    cp -r /tmp/bilresa/blueprints/automation/ikea_bilresa /config/blueprints/automation/
  fi
  rm -rf /tmp/bilresa /tmp/bilresa.tar.gz
  echo "$BILRESA_VERSION" > "$BILRESA_DIR/.installed_version"
  echo "IKEA Bilresa installed"
fi
