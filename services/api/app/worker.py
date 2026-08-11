"""Worker entry point. The next iteration consumes Redis jobs and invokes the medical skill adapter."""

from __future__ import annotations

import time


def main() -> None:
    while True:
        # Keep the process boundary explicit: API requests never run statistical code.
        time.sleep(60)


if __name__ == "__main__":
    main()
