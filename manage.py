#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""

import os
import sys
from pathlib import Path


def _settings_module_from_env_file():
    """DJANGO_SETTINGS_MODULE from .env, so scheduled tasks on the server use the
    production settings without anyone having to remember to set it."""
    env_file = Path(__file__).resolve().parent / ".env"
    try:
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key.strip() == "DJANGO_SETTINGS_MODULE" and value.strip():
                return value.strip().strip("'\"")
    except OSError:
        pass
    return None


def main():
    # Order: the environment, then .env, then development settings.
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", _settings_module_from_env_file() or "config.settings.dev")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
