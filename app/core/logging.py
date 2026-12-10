import logging
import sys


def configure_logging(debug: bool = False) -> None:
    """Configure application-wide stdout logging."""
    level = logging.DEBUG if debug else logging.INFO
    root_logger = logging.getLogger()

    if not root_logger.handlers:
        logging.basicConfig(
            level=level,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            handlers=[logging.StreamHandler(sys.stdout)],
        )
    else:
        root_logger.setLevel(level)
