import warnings

from loguru import logger

from woningwaardering.stelsels.builders import (
    WaarderingBuilder,
    WaarderingsgroepBuilder,
)
from woningwaardering.stelsels.utils import (
    classificeer_ruimte,
    meld_niet_meetellende_ruimte,
    oppervlakte_inclusief_verbonden_kasten,
    rond_af,
    voeg_oppervlakte_kasten_toe_aan_ruimte,
)
from woningwaardering.vera.bvg.generated import (
    EenhedenRuimte,
)
from woningwaardering.vera.referentiedata import (
    Meeteenheid,
    Ruimtesoort,
    Woningwaarderingstelselgroep,
)


def waardeer_oppervlakte_van_vertrek(
    ruimte: EenhedenRuimte,
    *,
    waarderingsgroep_builder: WaarderingsgroepBuilder | WaarderingBuilder,
) -> list[WaarderingBuilder]:
    if not classificeer_ruimte(ruimte) == Ruimtesoort.vertrek:
        meld_niet_meetellende_ruimte(
            ruimte, Woningwaarderingstelselgroep.oppervlakte_van_vertrekken
        )
        return []

    if not ruimte.oppervlakte:
        warnings.warn(
            f"Ruimte '{ruimte.naam}' ({ruimte.id}): heeft geen oppervlakte",
            UserWarning,
        )
        logger.info(
            f"Ruimte '{ruimte.naam}' ({ruimte.id}): telt niet mee voor {Woningwaarderingstelselgroep.oppervlakte_van_vertrekken.naam}"
        )
        return []

    criterium_naam = voeg_oppervlakte_kasten_toe_aan_ruimte(ruimte)
    oppervlakte_met_kasten = oppervlakte_inclusief_verbonden_kasten(ruimte)

    logger.info(
        f"Ruimte '{ruimte.naam}' ({ruimte.id}): van {oppervlakte_met_kasten:.2f}m² "
        f"telt mee voor {Woningwaarderingstelselgroep.oppervlakte_van_vertrekken.naam}"
    )

    return [
        waarderingsgroep_builder.met_onderliggend(
            id=ruimte.id,
            naam=criterium_naam,
            meeteenheid=Meeteenheid.vierkante_meter_m2,
            aantal=float(rond_af(oppervlakte_met_kasten, decimalen=2)),
        )
    ]
