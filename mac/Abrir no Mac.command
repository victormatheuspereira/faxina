#!/bin/bash
# Abre a Faxina Mac com dois cliques.
cd "$(dirname "$0")" || exit 1
exec /usr/bin/python3 faxina.py "$@"
