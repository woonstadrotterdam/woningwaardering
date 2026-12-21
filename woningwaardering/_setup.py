import locale
import os
import sys
import time
import warnings
from decimal import BasicContext, setcontext
from types import TracebackType

from loguru import logger

from woningwaardering._logging import log_userwarning

# Set context for all calculations to avoid rounding errors
# See https://docs.python.org/3/library/decimal.html#rounding
setcontext(BasicContext)

default_timezone = "Europe/Amsterdam"


def setup_timezone() -> None:
    timezone = os.environ.get("TZ")

    if timezone is None:
        logger.debug('Geen environment variable "TZ" gevonden')
        logger.debug(f"Tijdzone wordt ingesteld op {default_timezone}")
        os.environ["TZ"] = default_timezone
        time.tzset()
    else:
        logger.debug(f'Tijdzone ingesteld via environment variable "TZ": {timezone}')


def setup_locale() -> None:
    try:
        locale.setlocale(locale.LC_ALL, "nl_NL.UTF-8")
        logger.debug(f"Locale ingesteld op: {locale.getlocale()}")
    except locale.Error as e:
        logger.warning(f"Locale kon niet worden ingesteld: {e}")


def handle_unhandled_exception(
    exception_type: type[BaseException],
    exception_value: BaseException,
    exception_traceback: TracebackType | None,
) -> None:
    """
    Deze functie zorgt ervoor dat onverwachte uitzonderingen gelogged worden
    en negeert daarbij uitzonderingen die ontstaan zijn door een KeyboardInterrupt.
    Als de uitzondering van het type `KeyboardInterrupt` is, wordt de uitvoering
    onderbroken zonder enige verdere actie.
    Een voorbeeld van een `KeyboardInterrupt` is wanneer een gebruiker op Ctrl+C drukt.
    """
    if issubclass(exception_type, KeyboardInterrupt):
        return
    logger.error(exception_value)
    sys.__excepthook__(exception_type, exception_value, exception_traceback)


def initialize() -> None:
    logger.disable("woningwaardering")
    setup_locale()
    setup_timezone()
    sys.excepthook = handle_unhandled_exception
    # Een `UserWarning` van woningwaardering zelf wordt een error. Een warning van
    # een andere package of van de applicatie volgt de filters van de applicatie.
    # Het filter kijkt naar de module waar de warning bij hoort. Met `stacklevel`
    # is dat de module van de aanroeper: die moet dan ook in woningwaardering zitten.
    warnings.filterwarnings(
        "error",
        category=UserWarning,
        module=r"woningwaardering(\.|$)",
    )
    # Toon package-DeprecationWarnings (bijv. verouderde input-aliassen) zonder
    # ze tot error te promoveren — in tegenstelling tot UserWarning.
    warnings.filterwarnings(
        "default",
        category=DeprecationWarning,
        module=r"woningwaardering(\.|$)",
    )
    warnings.showwarning = log_userwarning
