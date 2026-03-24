"""
Main entry point for the cleaner package.
"""
import sys
from pathlib import Path

def main() -> None:
    """Main entry point."""
    # Ensure the project root is first on sys.path so imports like
    # `import logging` resolve to the stdlib `logging` module rather
    # than a local `logging.py` when the script is executed directly.
    project_root = Path(__file__).resolve().parent.parent
    sys.path[0] = str(project_root)

    # Use package-style import so the module is resolvable when
    # `sys.path[0]` is set to the project root above.
    from cleaner.cli import CLI
    
    # Run CLI and exit with appropriate code
    exit_code = CLI.run()
    sys.exit(exit_code)

if __name__ == "__main__":
    main()