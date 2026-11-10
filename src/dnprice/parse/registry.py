"""Source name -> parser function, the one place Silver looks parsers up.

Silver takes the mapping as an argument, so tests pass fakes instead.
"""

from collections.abc import Callable

from dnprice.ingest.bronze import BronzeRecord
from dnprice.parse.common import ParsedListing
from dnprice.parse.mogi import parse_mogi
from dnprice.parse.muaban import parse_muaban

Parser = Callable[[BronzeRecord], ParsedListing]

PARSERS: dict[str, Parser] = {"mogi": parse_mogi, "muaban": parse_muaban}


def default_parsers() -> dict[str, Parser]:
    return dict(PARSERS)
