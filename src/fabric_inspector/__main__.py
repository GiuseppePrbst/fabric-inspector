"""Module entry point for the MCP server."""

from fabric_inspector.server import run


def main() -> None:
    """Run the MCP server over standard input/output."""
    run()


if __name__ == "__main__":
    main()
