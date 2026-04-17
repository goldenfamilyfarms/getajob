"""Allow running the platform via `python -m automation_platform`."""

from automation_platform.cli.app import app


def main() -> None:
    app()


if __name__ == "__main__":
    main()
