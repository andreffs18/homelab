#!/bin/sh
# The text arrives as one argument ($1), never through a shell. Cut to 300 characters so a long
# text can't hog the speakers. Card 0, device 0 is the analog output.
# Plays at full Master volume, then puts the previous volume back (also if playing fails). The lock
# makes concurrent requests wait their turn, so one can't save another's "full" as the old volume.
set -eu
# Piper phonemizes through espeak-ng and aborts ("Phonemes must be one codepoint") without a UTF-8
# locale. webhook starts this script with a bare environment, so set it here.
export LC_ALL=C.UTF-8
exec 9>/tmp/speak.lock
flock 9
text=$(printf '%.300s' "$1")
wav=$(mktemp -t speak.XXXXXX)
# Raw level of the first channel, e.g. "40". Empty if there is no Master control.
old=$(amixer -c 0 sget Master | sed -n 's/.*Playback \([0-9]*\) \[.*/\1/p' | head -n 1 || true)
restore() {
  rm -f "$wav"
  [ -z "$old" ] || amixer -c 0 -q sset Master "$old"
}
trap restore EXIT
amixer -c 0 -q sset Master 100%
printf '%s' "$text" | /piper/piper/piper --model /piper/voice.onnx --output_file "$wav" --quiet
aplay -D plughw:0,0 "$wav"
