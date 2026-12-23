#!/usr/bin/env python3
"""Cookworm configuration I/O

Loads and saves the configuration for the aforementioned.

Copyright 2025 Wilbur Jaywright d.b.a. Marswide BGL.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.

S.D.G."""

import os
import os.path as op
from pathlib import Path
import yaml
from . import utils

# The text encoding of the config file
CONFIG_ENC = "utf-8"


# The location of the config file
CONFIG_FILE = Path("~", ".cookworm", "config.yaml").expanduser()

# The user specified a game path for this launch
# Set this variable externally
game_path_specified: str = None


def resolve_game_path(stored_path: str | None) -> str:
    """Choose a game path from the config, then the OS defaults.

    First check for a valid option-specified path, then fall back to the stored configpath, then the OS defaults. If all three fail, return an empty string.
    """
    if game_path_specified:
        print("Game path specified for this launch:", game_path_specified)
        if not utils.is_game_path_valid(game_path_specified):
            print("Specified game path is not valid.")
        else:
            return game_path_specified

    if stored_path:
        print("Config stored game path:", stored_path)
        if utils.is_game_path_valid(stored_path):
            print("Stored game path is valid.")
            return str(stored_path)
        print("Stored game path is not valid.")
    else:
        print("Config has no stored game path.")

    found = utils.find_os_game_path()
    if found:
        return str(found)

    print("No valid game path found.")
    return ""


def load_config():
    """Load the config for the editor, or return blank new config"""
    if not CONFIG_FILE.exists():
        config = {}
        stored_path = None
    else:
        with open(CONFIG_FILE, encoding=CONFIG_ENC) as f:
            config = yaml.safe_load(f.read()) or {}
        stored_path = config.get("gamePath")

    # Avoid loading the game path as a Path object
    # If the user specified a game path via CLI, that always wins
    config["gamePath"] = resolve_game_path(stored_path)

    return config


def save_config(config):
    """Save the config for the editor"""

    # Ensure the config folder exists
    os.makedirs(op.dirname(CONFIG_FILE), exist_ok=True)

    # Actually write the configuration file
    with open(CONFIG_FILE, "w", encoding=CONFIG_ENC) as f:
        f.write(yaml.dump(config))
