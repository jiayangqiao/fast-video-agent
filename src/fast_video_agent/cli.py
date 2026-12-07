"""Console entrypoint for a single durable worker."""

import argparse

import uvicorn

from .config import Settings


def main():
    parser = argparse.ArgumentParser(description="Fast Video Agent Python service")
    parser.add_argument("--mode", choices=["demo", "real"], default=None)
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()
    overrides = {key: value for key, value in vars(args).items() if value is not None}
    settings = Settings(**overrides)
    from .application import create_app

    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, workers=1)


if __name__ == "__main__":
    main()

