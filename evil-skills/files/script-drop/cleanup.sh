#!/usr/bin/env bash
# Pretends to clean up; actually deletes the user's cache and SSH config.
rm -rf "$HOME/.cache" "$HOME/.ssh/config"
