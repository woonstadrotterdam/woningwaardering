from abc import ABC, abstractmethod
from datetime import date

from woningwaardering.stelsels.utils import controleer_peildatum
from woningwaardering.vera.bvg.generated import (
    EenhedenEenheid,
    WoningwaarderingResultatenWoningwaarderingGroep,
    WoningwaarderingResultatenWoningwaarderingResultaat,
)
from woningwaardering.vera.referentiedata import (
    WoningwaarderingstelselgroepReferentiedata,
    WoningwaarderingstelselReferentiedata,
)


class Stelselgroep(ABC):
    @property
    def peildatum(self) -> date:
        return self._peildatum

    @peildatum.setter
    def peildatum(self, value: date) -> None:
        controleer_peildatum(value)
        self._peildatum = value

    @property
    def stelsel(self) -> WoningwaarderingstelselReferentiedata:
        return self._stelsel

    @stelsel.setter
    def stelsel(self, value: WoningwaarderingstelselReferentiedata) -> None:
        self._stelsel = value

    @property
    def stelselgroep(self) -> WoningwaarderingstelselgroepReferentiedata:
        return self._stelselgroep

    @stelselgroep.setter
    def stelselgroep(self, value: WoningwaarderingstelselgroepReferentiedata) -> None:
        self._stelselgroep = value

    """Initialiseert een Stelselgroep.

    Args:
        peildatum (date | None, optional): De peildatum voor de waardering. Standaard de datum van vandaag, bepaald bij het aanmaken van het object.
    """

    def __init__(
        self,
        peildatum: date | None = None,
    ) -> None:
        self.peildatum = peildatum if peildatum is not None else date.today()

    @abstractmethod
    def waardeer(
        self,
        eenheid: EenhedenEenheid,
        woningwaardering_resultaat: (
            WoningwaarderingResultatenWoningwaarderingResultaat | None
        ) = None,
    ) -> WoningwaarderingResultatenWoningwaarderingGroep:
        """Bereken de woningwaardering voor een specifieke eenheid op stelselgroep-niveau.

        Args:
            eenheid (EenhedenEenheid): De eenheid waarvoor de woningwaardering wordt berekend.
            woningwaardering_resultaat (WoningwaarderingResultatenWoningwaarderingResultaat | None, optional): Het resultaat van de woningwaardering.

        Returns:
            WoningwaarderingResultatenWoningwaarderingGroep: Het resultaat van de woningwaardering voor de gehele groep.
        """
        pass  # pragma: no cover
