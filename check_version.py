#!/usr/bin/env python3
"""Check and report the installed Steam version of Crimson Desert."""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import struct
import sys
from pathlib import Path
from typing import Any

APP_ID = "3321460"
DEFAULT_GAME_DIR = Path.home() / ".local/share/Steam/steamapps/common/Crimson Desert"


def load_dotenv(env_path: Path) -> dict[str, str]:
    """Parse simple KEY="VALUE" pairs from a .env file without executing it."""
    env: dict[str, str] = {}
    if not env_path.is_file():
        return env

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        value = os.path.expandvars(value.replace("$HOME", str(Path.home())))
        env[key] = value
    return env


def resolve_game_dir(cli_game_dir: str | None, env: dict[str, str]) -> Path:
    """Resolve the Crimson Desert installation directory."""
    if cli_game_dir:
        return Path(cli_game_dir).expanduser()

    if "GAME_DIR" in env and env["GAME_DIR"]:
        return Path(env["GAME_DIR"]).expanduser()

    if "PAMT_PATH" in env and env["PAMT_PATH"]:
        pamt = Path(env["PAMT_PATH"]).expanduser()
        # Typical PAMT_PATH: .../Crimson Desert/0012/0.pamt
        if pamt.parent.parent.is_dir():
            return pamt.parent.parent

    candidates = [
        DEFAULT_GAME_DIR,
        Path.home() / ".steam/steam/steamapps/common/Crimson Desert",
        Path.home() / ".var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Crimson Desert",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate

    return DEFAULT_GAME_DIR


def parse_paver(paver_path: Path) -> dict[str, Any]:
    """Parse meta/0.paver to extract the game version and optional DLC tags."""
    data = paver_path.read_bytes()
    if len(data) < 6:
        raise ValueError(f"0.paver is too small ({len(data)} bytes): {paver_path}")

    major, minor, patch = struct.unpack_from("<HHH", data, 0)
    version = f"{major}.{minor:02d}.{patch:02d}"

    dlcs: list[str] = []
    offset = 6
    if len(data) >= offset + 4:
        (dlc_count,) = struct.unpack_from("<I", data, offset)
        offset += 4
        for _ in range(dlc_count):
            if len(data) < offset + 4:
                break
            (str_len,) = struct.unpack_from("<I", data, offset)
            offset += 4
            if len(data) < offset + str_len:
                break
            dlcs.append(data[offset : offset + str_len].decode("utf-8", errors="replace"))
            offset += str_len

    return {
        "version": version,
        "major": major,
        "minor": minor,
        "patch": patch,
        "dlcs": dlcs,
    }


def parse_appmanifest(manifest_path: Path) -> dict[str, str]:
    """Extract top-level key/value pairs from Steam's appmanifest_*.acf."""
    if not manifest_path.is_file():
        return {}

    text = manifest_path.read_text(encoding="utf-8", errors="replace")
    result: dict[str, str] = {}
    for line in text.splitlines():
        match = re.match(r'^\s*"([^"]+)"\s+"([^"]*)"\s*$', line)
        if match:
            key, value = match.groups()
            result.setdefault(key, value)
    return result


def format_timestamp(epoch_str: str | None) -> str | None:
    """Format a Unix epoch string as a local ISO-like timestamp."""
    if not epoch_str or not epoch_str.isdigit():
        return None
    ts = int(epoch_str)
    if ts <= 0:
        return None
    dt = datetime.datetime.fromtimestamp(ts).astimezone()
    return dt.strftime("%Y-%m-%d %H:%M:%S %Z")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check and report the installed Steam version of Crimson Desert."
    )
    parser.add_argument(
        "--game-dir",
        help="Path to the Crimson Desert Steam directory (defaults to .env or standard Steam path)",
    )
    parser.add_argument(
        "--short",
        action="store_true",
        help="Print only the game version string (e.g. 2.07.01)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output version and Steam metadata as JSON",
    )
    args = parser.parse_args()

    repo_dir = Path(__file__).resolve().parent
    env = load_dotenv(repo_dir / ".env")
    game_dir = resolve_game_dir(args.game_dir, env)
    paver_path = game_dir / "meta" / "0.paver"

    if not paver_path.is_file():
        print(f"Error: Could not find version file at {paver_path}", file=sys.stderr)
        return 1

    paver_info = parse_paver(paver_path)
    version = paver_info["version"]

    if args.short:
        print(version)
        return 0

    # Steam appmanifest lives two levels up from .../steamapps/common/Crimson Desert
    manifest_path = game_dir.parent.parent / f"appmanifest_{APP_ID}.acf"
    manifest = parse_appmanifest(manifest_path)

    build_id = manifest.get("buildid")
    last_updated = format_timestamp(manifest.get("LastUpdated"))
    last_played = format_timestamp(manifest.get("LastPlayed"))
    steam_name = manifest.get("name", "Crimson Desert")
    env_new_version = env.get("NEW_VERSION")
    env_prev_version = env.get("PREVIOUS_VERSION")
    env_steam_build = env.get("STEAM_BUILD")

    version_matches = (version == env_new_version) if env_new_version else None
    build_matches = (build_id == env_steam_build) if (build_id and env_steam_build) else None

    if args.json:
        payload = {
            "game_version": version,
            "paver": paver_info,
            "game_dir": str(game_dir),
            "steam": {
                "appid": manifest.get("appid", APP_ID),
                "name": steam_name,
                "buildid": build_id,
                "last_updated": last_updated,
                "last_played": last_played,
                "manifest_path": str(manifest_path) if manifest_path.is_file() else None,
            },
            "env": {
                "previous_version": env_prev_version,
                "new_version": env_new_version,
                "steam_build": env_steam_build,
                "matches_new_version": version_matches,
                "matches_steam_build": build_matches,
            },
        }
        print(json.dumps(payload, indent=2))
        return 0

    print(f"Game:         {steam_name} (AppID {manifest.get('appid', APP_ID)})")
    print(f"Version:      {version}")
    if paver_info["dlcs"]:
        print(f"DLCs:         {', '.join(paver_info['dlcs'])}")
    if build_id:
        print(f"Steam Build:  {build_id}")
    if last_updated:
        print(f"Last Updated: {last_updated}")
    if last_played:
        print(f"Last Played:  {last_played}")
    print(f"Game Dir:     {game_dir}")

    if env_new_version or env_prev_version or env_steam_build:
        print("")
        print(
            f".env config:  PREVIOUS_VERSION={env_prev_version or '-'}, "
            f"NEW_VERSION={env_new_version or '-'}, "
            f"STEAM_BUILD={env_steam_build or '-'}"
        )
        if version_matches and build_matches is not False:
            print(f"Status:       Up to date (version {version}, build {build_id or '-'}).")
        else:
            diffs = []
            if version_matches is False:
                diffs.append(f"version {env_new_version} -> {version}")
            if build_matches is False:
                diffs.append(f"build {env_steam_build} -> {build_id}")
            print(f"Status:       Update detected ({', '.join(diffs)}).")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
