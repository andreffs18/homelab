#!/bin/sh
# Same as the speak script of 06-configure-vacuum-webhook.yaml: the text arrives as one argument
# ($1), never through a shell. Cut to 300 characters so a long text can't hog the speakers.
# Card 0, device 0 is the analog output, same as 03-configure-audio.yaml. The volume is the host's
# mixer state, set by that playbook.
set -eu
text=$(printf '%.300s' "$1")
wav=$(mktemp -t speak.XXXXXX)
trap 'rm -f "$wav"' EXIT
espeak-ng -v en-gb -s 150 -w "$wav" -- "$text"
aplay -D plughw:0,0 "$wav"
