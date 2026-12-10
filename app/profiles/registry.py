"""List of available profiles. A new client format = a new module here."""

from __future__ import annotations

from types import ModuleType

from . import lidl_allteq

PROFILES: dict[str, ModuleType] = {lidl_allteq.PROFILE_ID: lidl_allteq}


def get_profile(profile_id: str) -> ModuleType:
    return PROFILES.get(profile_id) or lidl_allteq
