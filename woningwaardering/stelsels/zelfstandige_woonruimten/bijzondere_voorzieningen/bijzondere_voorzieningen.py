from datetime import date

from loguru import logger

from woningwaardering.stelsels.builders import WaarderingsgroepBuilder
from woningwaardering.stelsels.gedeelde_logica import (
    waardeer_bijzondere_voorzieningen,
)
from woningwaardering.stelsels.stelselgroep import Stelselgroep
from woningwaardering.stelsels.zelfstandige_woonruimten.punten_voor_de_woz_waarde.punten_voor_de_woz_waarde import (
    MAXIMERING_WOZ_PUNTEN_CRITERIUM_ID,
    NIEUWBOUW_MINIMUM_PUNTEN_CRITERIUM_ID,
)
from woningwaardering.vera.bvg.generated import (
    EenhedenEenheid,
    WoningwaarderingResultatenWoningwaarderingGroep,
    WoningwaarderingResultatenWoningwaarderingResultaat,
)
from woningwaardering.vera.referentiedata import (
    Woningwaarderingstelsel,
    Woningwaarderingstelselgroep,
)

# Wettekst, Bijlage I onder A, onderdeel 12: "35% van de ingevolge de onderdelen 1
# tot en met 11.1 toegekende punten". Het nieuwbouwminimum (11.2) en de cap op de
# WOZ (11.3) tellen dus niet mee in de grondslag; zie de implementatietoelichting,
# 2.12.1.
UITGESLOTEN_ZORGWONING_GRONDSLAG_CRITERIUM_IDS = [
    NIEUWBOUW_MINIMUM_PUNTEN_CRITERIUM_ID,
    MAXIMERING_WOZ_PUNTEN_CRITERIUM_ID,
]


class BijzondereVoorzieningen(Stelselgroep):
    def __init__(
        self,
        peildatum: date = date.today(),
    ) -> None:
        self.stelsel = Woningwaarderingstelsel.zelfstandige_woonruimten
        self.stelselgroep = Woningwaarderingstelselgroep.bijzondere_voorzieningen
        super().__init__(peildatum=peildatum)

    def waardeer(
        self,
        eenheid: EenhedenEenheid,
        woningwaardering_resultaat: (
            WoningwaarderingResultatenWoningwaarderingResultaat | None
        ) = None,
    ) -> WoningwaarderingResultatenWoningwaarderingGroep:
        waarderingsgroep_builder = WaarderingsgroepBuilder(
            self.stelsel, self.stelselgroep
        )

        waardeer_bijzondere_voorzieningen(
            peildatum=self.peildatum,
            eenheid=eenheid,
            stelselgroepen_zonder_opslag=[
                Woningwaarderingstelselgroep.prijsopslag_monumenten_en_nieuwbouw,
                self.stelselgroep,
            ],
            stelsel=self.stelsel,
            uitgesloten_zorgwoning_grondslag_criterium_ids=UITGESLOTEN_ZORGWONING_GRONDSLAG_CRITERIUM_IDS,
            waarderingsgroep_builder=waarderingsgroep_builder,
            woningwaardering_resultaat=woningwaardering_resultaat,
        )

        woningwaardering_groep = waarderingsgroep_builder.build()

        logger.info(
            f"Eenheid ({eenheid.id}): krijgt in totaal {woningwaardering_groep.punten} punten voor {self.stelselgroep.naam}"
        )

        return woningwaardering_groep
