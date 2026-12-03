#!/bin/sh
# Schermata dell'installatore: un solo programma a tutto schermo, tastiera italiana.
setxkbmap it
xset s off -dpms 2>/dev/null
openbox &
exec /opt/installatore/interfaccia.py
