"""Shared records for source inventories and located evidence."""

from dataclasses import dataclass


class LibraryError(ValueError):
    """A problem with the inventory, input material or requested use."""


class StaleSourceError(LibraryError):
    """A file no longer matches the original source fingerprint."""


PARTITIONS = ("training", "development", "evaluation")


@dataclass(frozen=True)
class Source:
    """One revision. Its ID is unique within the inventory."""

    id: str
    revision: str
    family: str
    uses: frozenset[str] = frozenset()
    related: tuple[str, ...] = ()
    title: str | None = None
    path: str | None = None
    sha256: str | None = None


@dataclass(frozen=True)
class Passage:
    """A retrievable piece of a source, with a format-specific location."""

    location: str
    text: str
