# Copyright (c) 2025 Titouan Le Gourrierec
"""Exceptions raised by elevatr."""


class ElevatrError(Exception):
    """Base class of all the exceptions raised by elevatr."""


class DownloadError(ElevatrError, RuntimeError):
    """A tile could not be downloaded, or the server returned an unexpected response."""


class DownloadCancelledError(ElevatrError):
    """The download was cancelled, by the user or because confirmation could not be asked."""
