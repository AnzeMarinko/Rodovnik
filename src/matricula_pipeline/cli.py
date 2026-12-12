"""Local command-line entry point."""

import argparse
from pathlib import Path
from typing import cast

from waitress import serve

from .web.app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Lokalna rodoslovna zbirka Rodovnik.")
    commands = parser.add_subparsers(dest="command", required=True)
    web = commands.add_parser("web", help="Zaženi spletni vmesnik.")
    web.add_argument("--host", default="127.0.0.1", help="Naslov poslušanja strežnika.")
    web.add_argument(
        "--port", type=int, default=5000, help="Vrata spletnega strežnika."
    )
    web.add_argument("--data-dir", type=Path, help="Mapa za lokalne podatke.")
    arguments = parser.parse_args()
    data_directory = cast(Path | None, arguments.data_dir)
    database_path = data_directory / "matricula.db" if data_directory else None
    host = cast(str, arguments.host)
    port = cast(int, arguments.port)
    print(f"Zaganjam Rodovnik na {host}:{port}.", flush=True)
    serve(create_app(database_path), host=host, port=port)
