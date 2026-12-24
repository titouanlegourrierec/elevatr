# Copyright (c) 2025 Titouan Le Gourrierec
"""Progress messages shown when ``verbose=True``."""

import logging
import sys

from tqdm import tqdm


logger = logging.getLogger("elevatr")


def report(message: str, *, verbose: bool) -> None:
    """
    Show a progress message to the user, or log it at debug level.

    ``tqdm.write`` keeps the message from breaking an active progress bar.

    Args:
        message (str): The message.
        verbose (bool): If True, print the message on stderr; otherwise only log it at debug level.

    """
    if verbose:
        tqdm.write(message, file=sys.stderr)
    else:
        logger.debug(message)
