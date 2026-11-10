"""Source name -> parser function, the one place Silver looks parsers up.

`default_parsers()` imports each parser lazily so this module works while a parser is still
unwritten; Silver itself takes the mapping as an argument, so tests pass fakes.
"""

from collections.abc import Callable

from dnprice.ingest.bronze import BronzeRecord
from dnprice.parse.common import ParsedListing

Parser = Callable[[BronzeRecord], ParsedListing]

PARSERS: dict[str, Parser] = {}


def default_parsers() -> dict[str, Parser]:
    found: dict[str, Parser] = dict(PARSERS)
    try:
        from dnprice.parse.mogi import parse_mogi  # type: ignore[import-not-found,import-untyped,unused-ignore]

        found.setdefault("mogi", parse_mogi)
    except ImportError:
        pass
    try:
        from dnprice.parse.muaban import (  # type: ignore[import-not-found,import-untyped,unused-ignore]
            parse_muaban,
        )

        found.setdefault("muaban", parse_muaban)
    except ImportError:
        pass
    return found
