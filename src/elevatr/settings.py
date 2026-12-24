# Copyright (c) 2025 Titouan Le Gourrierec
"""
Global settings that can be changed by the user.

Change them right after importing the package, for example::

    import elevatr as elv

    elv.settings.cache_folder = "/data/elevatr-cache"
    elv.settings.max_workers = 16

Attributes:
    ask_confirmation (bool): Ask for confirmation before a download larger than ``min_size_for_confirmation``.
        In a non-interactive session (script, CI), a large download raises
        :class:`~elevatr.exceptions.DownloadCancelledError` instead of waiting for an answer.
    min_size_for_confirmation (float): Estimated download size, in GB, above which confirmation is required.
    cache_folder (str): Folder where tiles, basemaps and 3D renders are stored. Defaults to the user cache
        folder of the operating system (for example ``~/.cache/elevatr`` on Linux).
    max_workers (int): Number of tiles downloaded in parallel.
    timeout (float): Timeout, in seconds, of each HTTP request.
    max_retries (int): Number of retries for a failed HTTP request (connection errors, 429 and 5xx responses).

"""

from platformdirs import user_cache_dir


ask_confirmation: bool = True
min_size_for_confirmation: float = 1.0  # GB
cache_folder: str = user_cache_dir("elevatr", appauthor=False)
max_workers: int = 8
timeout: float = 30.0
max_retries: int = 3
