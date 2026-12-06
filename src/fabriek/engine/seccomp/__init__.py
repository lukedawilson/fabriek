"""Compatibility facade for the relocated peer implementation."""

from fabriek.backends.docker.seccomp import *  # noqa: F401,F403
from fabriek.backends.docker.seccomp import (  # noqa: F401
    _profile_path
)
