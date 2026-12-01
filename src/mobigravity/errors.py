# SPDX-License-Identifier: LGPL-3.0-or-later
"""Exception types. Every error carries a message meant to be shown to the user as is."""


class MobiGravityError(Exception):
    """Base class for errors MobiGravity reports to the user."""

    hint: str | None = None

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        if hint is not None:
            self.hint = hint


class InputError(MobiGravityError):
    """The input file is missing, unreadable, or not an APK / APK bundle."""


class AxmlError(MobiGravityError):
    """A binary XML file could not be parsed or written."""


class ValidationError(MobiGravityError):
    """The input is a readable APK but not one MobiGravity should patch."""


class UnsupportedVersionError(ValidationError):
    """The Antigravity version is not in the supported-versions list."""


class PatchError(MobiGravityError):
    """A patch could not be applied."""


class SigningError(MobiGravityError):
    """Signing or signature verification failed."""
