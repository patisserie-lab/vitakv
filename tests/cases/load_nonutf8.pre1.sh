#!/usr/bin/env bash
# A SAVE file whose value holds bytes that are not valid UTF-8 (#80).
printf "k\tv\n" > ok.db
printf "k\ta\377\376b\n" > bad.db
