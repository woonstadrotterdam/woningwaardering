from datetime import date
from decimal import Decimal
from typing import Iterator

from loguru import logger

from woningwaardering.stelsels.builders import (
    WaarderingBuilder,
    WaarderingsgroepBuilder,
)
from woningwaardering.stelsels.gedeelde_logica.prijsopslag_monumenten import (
    opslag_beschermd_stads_of_dorpsgezicht,
    opslag_gemeentelijk_of_provinciaal_monument,
    opslag_rijksmonument,
)
from woningwaardering.stelsels.stelselgroep import Stelselgroep
from woningwaardering.stelsels.utils import vul_monumenten_aan
from woningwaardering.vera.bvg.generated import (
    EenhedenEenheid,
    WoningwaarderingResultatenWoningwaarderingGroep,
    WoningwaarderingResultatenWoningwaarderingResultaat,
)
from woningwaardering.vera.referentiedata import (
    Woningwaarderingstelsel,
    Woningwaarderingstelselgroep,
)


class PrijsopslagMonumenten(Stelselgroep):
    def __init__(
        self,
        peildatum: date | None = None,
    ) -> None:
        self.stelsel = Woningwaarderingstelsel.onzelfstandige_woonruimten
        self.stelselgroep = Woningwaarderingstelselgroep.prijsopslag_monumenten
        super().__init__(
            peildatum=peildatum,
        )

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

        for _ in self._genereer_woningwaarderingen(
            self.peildatum,
            eenheid,
            waarderingsgroep_builder,
        ):
            pass

        woningwaardering_groep = waarderingsgroep_builder.build()

        opslagpercentage = float(
            sum(
                Decimal(str(woningwaardering.opslagpercentage))
                for woningwaardering in woningwaardering_groep.woningwaarderingen or []
                if woningwaardering.opslagpercentage is not None
            )
        )

        woningwaardering_groep.opslagpercentage = opslagpercentage

        logger.info(
            f"Eenheid ({eenheid.id}) krijgt in totaal {woningwaardering_groep.punten} punten en een opslagpercentage van {opslagpercentage:.0%} voor {self.stelselgroep.naam}"
        )
        return woningwaardering_groep

    @staticmethod
    def _genereer_woningwaarderingen(
        peildatum: date,
        eenheid: EenhedenEenheid,
        waarderingsgroep_builder: WaarderingsgroepBuilder,
    ) -> Iterator[WaarderingBuilder | None]:
        vul_monumenten_aan(eenheid)

        yield opslag_rijksmonument(
            peildatum,
            eenheid,
            waarderingsgroep_builder=waarderingsgroep_builder,
        )
        yield opslag_gemeentelijk_of_provinciaal_monument(
            eenheid,
            waarderingsgroep_builder=waarderingsgroep_builder,
        )
        yield opslag_beschermd_stads_of_dorpsgezicht(
            eenheid,
            waarderingsgroep_builder=waarderingsgroep_builder,
        )
