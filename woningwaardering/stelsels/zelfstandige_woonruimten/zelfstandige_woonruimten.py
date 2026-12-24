import warnings
from datetime import date

from loguru import logger

from woningwaardering.stelsels.stelsel import Stelsel
from woningwaardering.stelsels.utils import gedeeld_met_onzelfstandige_woonruimten
from woningwaardering.stelsels.zelfstandige_woonruimten import (
    BijzondereVoorzieningen,
    Buitenruimten,
    Energieprestatie,
    GemeenschappelijkeParkeerruimten,
    GemeenschappelijkeVertrekkenOverigeRuimtenEnVoorzieningen,
    Keuken,
    OppervlakteVanOverigeRuimten,
    OppervlakteVanVertrekken,
    PrijsopslagMonumentenEnNieuwbouw,
    PuntenVoorDeWozWaarde,
    Sanitair,
    VerkoelingEnVerwarming,
)
from woningwaardering.vera.bvg.generated import (
    EenhedenEenheid,
    WoningwaarderingResultatenWoningwaarderingResultaat,
)
from woningwaardering.vera.referentiedata import (
    Woningwaarderingstelsel,
    WoningwaarderingstelselgroepReferentiedata,
)


def _zonder_aantal_onzelfstandige_woonruimten(
    eenheid: EenhedenEenheid,
) -> EenhedenEenheid:
    """Geef een kopie van de eenheid zonder `gedeeld_met_aantal_onzelfstandige_woonruimten`.

    Een zelfstandige woonruimte kent één deler: het aantal adressen. Wettekst,
    Bijlage I onder A, toelichting, rubriek 9, stap 5: "Deel dit aantal punten door
    het aantal adressen dat toegang heeft tot de gemeenschappelijke binnenruimten".
    Alleen onder B (onzelfstandig) volgt een tweede deling.

    Args:
        eenheid (EenhedenEenheid): De eenheid van de aanroeper; die blijft ongewijzigd.

    Returns:
        EenhedenEenheid: De kopie, of de eenheid zelf als geen ruimte het veld gebruikt.
    """
    if not any(map(gedeeld_met_onzelfstandige_woonruimten, eenheid.ruimten or [])):
        return eenheid

    ruimten = []
    for ruimte in eenheid.ruimten or []:
        if not gedeeld_met_onzelfstandige_woonruimten(ruimte):
            ruimten.append(ruimte)
            continue
        warnings.warn(
            f"Ruimte '{ruimte.naam}' ({ruimte.id}) heeft 'gedeeld_met_aantal_onzelfstandige_woonruimten' {ruimte.gedeeld_met_aantal_onzelfstandige_woonruimten}, maar de eenheid wordt gewaardeerd als zelfstandige woonruimte. Is de eenheid zelfstandig, laat dan 'gedeeld_met_aantal_onzelfstandige_woonruimten' van de ruimte leeg. Is de eenheid onzelfstandig, zet dan 'woningwaarderingstelsel' van de eenheid op {Woningwaarderingstelsel.onzelfstandige_woonruimten}",
            UserWarning,
        )
        logger.info(
            f"Ruimte '{ruimte.naam}' ({ruimte.id}) wordt gewaardeerd zonder deling door {ruimte.gedeeld_met_aantal_onzelfstandige_woonruimten} onzelfstandige woonruimten"
        )
        ruimten.append(
            ruimte.model_copy(
                update={"gedeeld_met_aantal_onzelfstandige_woonruimten": None}
            )
        )
    return eenheid.model_copy(update={"ruimten": ruimten})


class ZelfstandigeWoonruimten(Stelsel):
    def __init__(self, peildatum: date | None = None) -> None:
        super().__init__(
            stelsel=Woningwaarderingstelsel.zelfstandige_woonruimten,
            peildatum=peildatum,
            stelselgroepen=[
                OppervlakteVanVertrekken,
                OppervlakteVanOverigeRuimten,
                VerkoelingEnVerwarming,
                Buitenruimten,
                Energieprestatie,
                Keuken,
                Sanitair,
                GemeenschappelijkeParkeerruimten,
                GemeenschappelijkeVertrekkenOverigeRuimtenEnVoorzieningen,
                PuntenVoorDeWozWaarde,  # LET OP: deze stelselgroep dient als twee na laatste te worden uitgevoerd
                BijzondereVoorzieningen,  # LET OP: deze stelselgroep dient als een na laatste te worden uitgevoerd
                PrijsopslagMonumentenEnNieuwbouw,  # LET OP: deze stelselgroep dient als laatste te worden uitgevoerd
            ],
        )

    def _waardeer(
        self,
        eenheid: EenhedenEenheid,
        *,
        negeer_stelselgroep: WoningwaarderingstelselgroepReferentiedata | None,
    ) -> WoningwaarderingResultatenWoningwaarderingResultaat:
        te_waarderen_eenheid = _zonder_aantal_onzelfstandige_woonruimten(eenheid)
        try:
            return super()._waardeer(
                te_waarderen_eenheid, negeer_stelselgroep=negeer_stelselgroep
            )
        finally:
            # De package bewaart de opgehaalde monumentstatus op de eenheid van de
            # aanroeper, zodat een volgende waardering hem niet opnieuw ophaalt.
            eenheid.monumenten = te_waarderen_eenheid.monumenten
