"""Errors shared by the source crawlers."""


class ParseError(Exception):
    """A page no longer has the expected structure, usually after a site redesign."""
