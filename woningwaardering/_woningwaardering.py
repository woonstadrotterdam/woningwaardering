from datetime import date

from woningwaardering.stelsels.onzelfstandige_woonruimten.onzelfstandige_woonruimten import (
    OnzelfstandigeWoonruimten,
)
from woningwaardering.stelsels.utils import controleer_peildatum
from woningwaardering.stelsels.zelfstandige_woonruimten.zelfstandige_woonruimten import (
    ZelfstandigeWoonruimten,
)
from woningwaardering.vera.bvg.generated import (
    EenhedenEenheid,
    WoningwaarderingResultatenWoningwaarderingResultaat,
)
from woningwaardering.vera.referentiedata import (
    Woningwaarderingstelsel,
)


class Woningwaardering:
    """Initialiseert een Woningwaardering object dat automatisch het juiste stelsel detecteert.

    Parameters:
        peildatum (date | None, optional): De peildatum voor de waardering. Standaard de datum van vandaag, bepaald bij het aanmaken van het object.

    Attributes:
        peildatum (date): De peildatum voor de waardering.
        stelsels (dict): Dictionary met alle beschikbare stelsels.
    """

    @property
    def peildatum(self) -> date:
        return self._peildatum

    @peildatum.setter
    def peildatum(self, value: date) -> None:
        controleer_peildatum(value)
        self._peildatum = value

    def __init__(self, peildatum: date | None = None) -> None:
        self.peildatum = peildatum if peildatum is not None else date.today()

    def waardeer(
        self,
        eenheid: EenhedenEenheid,
    ) -> WoningwaarderingResultatenWoningwaarderingResultaat:
        """Berekent de woningwaardering voor een eenheid door automatisch het juiste stelsel te detecteren.

        Parameters:
            eenheid (EenhedenEenheid): De eenheid waarvoor de woningwaardering wordt berekend.

        Returns:
            WoningwaarderingResultatenWoningwaarderingResultaat: Het resultaat van de woningwaardering.

        Raises:
            ValueError: Als het type woonruimte niet kan worden bepaald.
        """
        if (
            eenheid.woningwaarderingstelsel is None
            or eenheid.woningwaarderingstelsel is None
        ):
            raise ValueError(
                f"Eenheid ({eenheid.id}): woningwaarderingstelsel-attribuut ontbreekt in het inputmodel."
            )
        elif eenheid.woningwaarderingstelsel not in [
            Woningwaarderingstelsel.zelfstandige_woonruimten,
            Woningwaarderingstelsel.onzelfstandige_woonruimten,
        ]:
            raise ValueError(
                f"Eenheid ({eenheid.id}): ongeldig woningwaarderingsstelsel-attribuut: {eenheid.woningwaarderingstelsel}. Code moet één van {Woningwaarderingstelsel.zelfstandige_woonruimten} of {Woningwaarderingstelsel.onzelfstandige_woonruimten} zijn."
            )
        elif (
            eenheid.woningwaarderingstelsel
            == Woningwaarderingstelsel.zelfstandige_woonruimten
        ):
            stelsel: ZelfstandigeWoonruimten | OnzelfstandigeWoonruimten = (
                ZelfstandigeWoonruimten(peildatum=self.peildatum)
            )
        elif (
            eenheid.woningwaarderingstelsel
            == Woningwaarderingstelsel.onzelfstandige_woonruimten
        ):
            stelsel = OnzelfstandigeWoonruimten(peildatum=self.peildatum)

        return stelsel.waardeer(eenheid)
