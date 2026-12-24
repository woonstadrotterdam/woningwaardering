from datetime import date
from decimal import Decimal

from loguru import logger

from woningwaardering.stelsels import utils
from woningwaardering.stelsels.builders import (
    WaarderingBuilder,
    WaarderingsgroepBuilder,
)
from woningwaardering.stelsels.gedeelde_logica.parkeerruimten import (
    PUNTEN_PER_LAADPAAL,
    aantal_laadpalen,
    krijgt_punten_in_gemeenschappelijke_parkeerruimten,
)
from woningwaardering.vera.bvg.generated import (
    EenhedenEenheid,
    WoningwaarderingResultatenWoningwaarderingResultaat,
)
from woningwaardering.vera.referentiedata import (
    Doelgroep,
    Installatiesoort,
    Meeteenheid,
    Woningwaarderingstelsel,
    Woningwaarderingstelselgroep,
    WoningwaarderingstelselgroepReferentiedata,
    WoningwaarderingstelselReferentiedata,
)


def waardeer_bijzondere_voorzieningen(
    peildatum: date,
    eenheid: EenhedenEenheid,
    stelselgroepen_zonder_opslag: list[WoningwaarderingstelselgroepReferentiedata],
    stelsel: WoningwaarderingstelselReferentiedata,
    uitgesloten_zorgwoning_grondslag_criterium_ids: list[str] | None = None,
    *,
    waarderingsgroep_builder: WaarderingsgroepBuilder | WaarderingBuilder,
    woningwaardering_resultaat: (
        WoningwaarderingResultatenWoningwaarderingResultaat | None
    ) = None,
    log: bool = True,
) -> None:
    """Genereert de woningwaarderingen voor bijzondere voorzieningen.

    Args:
        peildatum (date): De peildatum.
        eenheid (EenhedenEenheid): De eenheid.
        stelselgroepen_zonder_opslag (list[WoningwaarderingstelselgroepReferentiedata]): De stelselgroepen die niet moeten worden opgehoogd met zorgwoning opslag.
        stelsel (WoningwaarderingstelselReferentiedata): Het woningwaarderingsstelsel.
        uitgesloten_zorgwoning_grondslag_criterium_ids (list[str] | None): De criterium-id's die niet meetellen in de zorgwoninggrondslag.
        waarderingsgroep_builder (WaarderingsgroepBuilder | WaarderingBuilder): waarderingsgroep of bestaande waardering in de hiërarchie.
        woningwaardering_resultaat (WoningwaarderingResultatenWoningwaarderingResultaat | None): Het woningwaardering resultaat.
        log (bool): False voor een hulpberekening: dan geeft de functie geen logregels,
            omdat de stelselgroep Bijzondere voorzieningen ze zelf geeft.
    """
    _opslag_zorgwoning(
        peildatum,
        eenheid,
        stelselgroepen_zonder_opslag,
        stelsel,
        uitgesloten_zorgwoning_grondslag_criterium_ids,
        waarderingsgroep_builder,
        woningwaardering_resultaat,
        log=log,
    )
    _aanbelfunctie_met_video_en_audioverbinding(
        eenheid, waarderingsgroep_builder, log=log
    )
    _laadpalen(eenheid, waarderingsgroep_builder, log=log)


def _opslag_zorgwoning(
    peildatum: date,
    eenheid: EenhedenEenheid,
    stelselgroepen_zonder_opslag: list[WoningwaarderingstelselgroepReferentiedata],
    stelsel: WoningwaarderingstelselReferentiedata,
    uitgesloten_zorgwoning_grondslag_criterium_ids: list[str] | None,
    waarderingsgroep_builder: WaarderingsgroepBuilder | WaarderingBuilder,
    woningwaardering_resultaat: (
        WoningwaarderingResultatenWoningwaarderingResultaat | None
    ) = None,
    *,
    log: bool = True,
) -> WaarderingBuilder | None:
    """Als sprake is van een zorgwoning, dan volgt er een opslag van 35% op het puntentotaal van
    de rubrieken 1 tot en met 11 (of 1 tot en met 10 voor onzelfstandige woonruimten) van het
    woningwaarderingsstelsel. Deze opslag wordt gedaan in de rubriek Bijzondere voorzieningen.

    Args:
        peildatum (date): De peildatum voor de berekening.
        eenheid (EenhedenEenheid): De eenheid die wordt gewaardeerd.
        stelselgroepen_zonder_opslag (list[WoningwaarderingstelselgroepReferentiedata]): Lijst van stelselgroepen die niet worden meegenomen in de opslag.
        stelsel (WoningwaarderingstelselReferentiedata): Het type woningwaarderingsstelsel.
        uitgesloten_zorgwoning_grondslag_criterium_ids (list[str] | None): De criterium-id's die niet meetellen in de zorgwoninggrondslag.
        waarderingsgroep_builder (WaarderingsgroepBuilder | WaarderingBuilder): waarderingsgroep of bestaande waardering in de hiërarchie.
        woningwaardering_resultaat (WoningwaarderingResultatenWoningwaarderingResultaat | None): Het bestaande waarderingsresultaat, indien aanwezig.
        log (bool): False voor een hulpberekening zonder logregels.

    Returns:
        WaarderingBuilder | None: De woningwaardering met 35% opslag als het een zorgwoning betreft, anders None.

    Raises:
        ValueError: Als het stelsel niet gelijk is aan zelfstandige woonruimten of onzelfstandige woonruimten.
    """
    if eenheid.doelgroep is None or (
        eenheid.doelgroep and eenheid.doelgroep != Doelgroep.zorg
    ):
        if log:
            logger.debug(
                f"Eenheid ({eenheid.id}) is geen zorgwoning en krijgt dus geen zorgwoningopslag"
            )
        return None

    if not woningwaardering_resultaat or not woningwaardering_resultaat.groepen:
        if log:
            logger.debug(
                f"Eenheid ({eenheid.id}): geen woningwaarderingresultaat gevonden; het woningwaarderingresultaat wordt aangemaakt"
            )
        if stelsel == Woningwaarderingstelsel.zelfstandige_woonruimten:
            # Inline: ZelfstandigeWoonruimten importeert deze stelselgroep (circulaire import).
            from woningwaardering.stelsels.zelfstandige_woonruimten.zelfstandige_woonruimten import (  # noqa: PLC0415
                ZelfstandigeWoonruimten,
            )

            woningwaardering_resultaat = ZelfstandigeWoonruimten(
                peildatum=peildatum
            ).waardeer(
                eenheid,
                negeer_stelselgroep=Woningwaarderingstelselgroep.bijzondere_voorzieningen,
            )

        elif stelsel == Woningwaarderingstelsel.onzelfstandige_woonruimten:
            # Inline: OnzelfstandigeWoonruimten importeert deze stelselgroep (circulaire import).
            from woningwaardering.stelsels.onzelfstandige_woonruimten.onzelfstandige_woonruimten import (  # noqa: PLC0415
                OnzelfstandigeWoonruimten,
            )

            woningwaardering_resultaat = OnzelfstandigeWoonruimten(
                peildatum=peildatum
            ).waardeer(
                eenheid,
                negeer_stelselgroep=Woningwaarderingstelselgroep.bijzondere_voorzieningen,
            )
        else:
            raise ValueError(
                f"Ongeldig stelsel {stelsel}. Bijzondere voorzieningen zijn alleen gedefinieerd voor {Woningwaarderingstelsel.zelfstandige_woonruimten.naam} en {Woningwaarderingstelsel.onzelfstandige_woonruimten.naam}"
            )

    uitgesloten_criterium_ids = set(
        uitgesloten_zorgwoning_grondslag_criterium_ids or []
    )
    puntentotaal = sum(
        Decimal(str(groep.punten or "0")) or Decimal()
        for groep in woningwaardering_resultaat.groepen or []
        if (
            groep.punten
            and groep.criterium_groep
            and groep.criterium_groep.stelselgroep not in stelselgroepen_zonder_opslag
        )
    )

    if uitgesloten_criterium_ids:
        # Voor zelfstandige zorgwoningen tellen rubriek 11.2 (§2.12 voetnoot 13) en
        # 11.3 niet mee in de 35%-grondslag. Wettekst, Bijlage I onder A, onderdeel
        # 12: "35% van de ingevolge de onderdelen 1 tot en met 11.1 toegekende
        # punten". Daarom trekken we die onderliggende criteria hier af.
        puntentotaal -= sum(
            (
                Decimal(str(waardering.punten))
                for groep in woningwaardering_resultaat.groepen or []
                for waardering in groep.woningwaarderingen or []
                if (
                    waardering.punten is not None
                    and waardering.criterium is not None
                    and waardering.criterium.id in uitgesloten_criterium_ids
                )
            ),
            start=Decimal("0"),
        )
        # 2.1.4 / 2.11.2: de punten van 11.1 (onderdeel I + II) liggen op een kwart
        # punt. De andere rubrieken liggen daar al op, dus ronden we het totaal af.
        puntentotaal = utils.rond_af_op_kwart(puntentotaal)

    grondslag_label = (
        "1 tot en met 11.1" if uitgesloten_criterium_ids else "1 tot en met 11"
    )
    if log:
        logger.debug(
            f"Eenheid ({eenheid.id}): het puntentotaal van de rubrieken {grondslag_label} van het woningwaarderingsstelsel is {puntentotaal}"
        )

    # De verhoging wordt niet apart afgerond: WaarderingsgroepBuilder.build rondt
    # de som van de rubriek één keer af. Wettekst, Bijlage I onder A, toelichting,
    # inleiding: "De waardering in punten per rubriek wordt na saldering afgerond
    # op 0,25 punt". Beleidsboek zelfstandig 2.1.4 en onzelfstandig 2.1.6: "Het
    # totaal aantal punten wordt per rubriek afgerond op 0,25 punt".
    verhoging = puntentotaal * Decimal("0.35")

    if log:
        logger.info(
            f"Eenheid ({eenheid.id}) is een zorgwoning: {verhoging} punten voor {Woningwaarderingstelselgroep.bijzondere_voorzieningen.naam}"
        )

    return waarderingsgroep_builder.met_onderliggend(
        id="zorgwoning_puntenverhoging",
        naam="Zorgwoning 35% puntenverhoging",
        punten=float(verhoging),
    )


def _aanbelfunctie_met_video_en_audioverbinding(
    eenheid: EenhedenEenheid,
    waarderingsgroep_builder: WaarderingsgroepBuilder | WaarderingBuilder,
    *,
    log: bool = True,
) -> WaarderingBuilder | None:
    """Een aanbelfunctie met video- en audioverbinding waarbij de voordeur
    automatisch kan worden geopend vanuit de woning wordt gewaardeerd
    met 0,25 punt.

    Args:
        eenheid (EenhedenEenheid): De eenheid waarvoor de opslag berekend wordt.
        waarderingsgroep_builder (WaarderingsgroepBuilder | WaarderingBuilder): waarderingsgroep of bestaande waardering in de hiërarchie.
        log (bool): False voor een hulpberekening zonder logregels.

    Returns:
        WaarderingBuilder | None: De woningwaardering met 0,25 punt
        als de eenheid een aanbelfunctie met video en audio heeft, anders None.
    """
    if not any(
        installatie == Installatiesoort.aanbelfunctie_met_video_en_audioverbinding
        for ruimte in (eenheid.ruimten or [])
        for installatie in (ruimte.installaties or [])
    ):
        if log:
            logger.debug(
                f"Eenheid ({eenheid.id}) heeft geen aanbelfunctie met video en audioverbinding"
            )
        return None

    if log:
        logger.info(
            f"Eenheid ({eenheid.id}) heeft een aanbelfunctie met video en audioverbinding: 0.25 punt voor {Woningwaarderingstelselgroep.bijzondere_voorzieningen.naam}"
        )

    return waarderingsgroep_builder.met_onderliggend(
        id="aanbelfunctie_met_video_en_audioverbinding",
        naam="Aanbelfunctie met video- en audioverbinding",
        punten=0.25,
    )


def _laadpalen(
    eenheid: EenhedenEenheid,
    waarderingsgroep_builder: WaarderingsgroepBuilder | WaarderingBuilder,
    *,
    log: bool = True,
) -> None:
    """Een laadpaal voor elektrisch rijden die exclusief bestemd is voor gebruik
    door de bewoners wordt gewaardeerd met 2 punten.

    De laadpaal volgt de ruimte waar hij bij hoort: krijgt die ruimte punten in
    rubriek 10 Gemeenschappelijke parkeerruimten, dan wordt de laadpaal daar
    gewaardeerd en hier niet — zo krijgt een laadpaal nooit in twee rubrieken
    punten. In alle andere gevallen wordt hij hier gewaardeerd, gedeeld door het
    aantal adressen en het aantal onzelfstandige woonruimten dat de ruimte deelt.

    Args:
        eenheid (EenhedenEenheid): De eenheid waarvoor de waardering berekend wordt.
        waarderingsgroep_builder (WaarderingsgroepBuilder | WaarderingBuilder): waarderingsgroep of bestaande waardering in de hiërarchie.
        log (bool): False voor een hulpberekening zonder logregels.
    """
    for ruimte in eenheid.ruimten or []:
        laadpalen = aantal_laadpalen(ruimte)
        if laadpalen == 0:
            continue
        if krijgt_punten_in_gemeenschappelijke_parkeerruimten(ruimte):
            if log:
                logger.debug(
                    f"Ruimte '{ruimte.naam}' ({ruimte.id}) wordt gewaardeerd in {Woningwaarderingstelselgroep.gemeenschappelijke_parkeerruimten.naam}: de laadpaal telt daar mee en niet in {Woningwaarderingstelselgroep.bijzondere_voorzieningen.naam}"
                )
            continue

        waardering = waarderingsgroep_builder.gedeeld_met(
            aantal_adressen=ruimte.gedeeld_met_aantal_adressen or 1,
            aantal_onzelfstandige_woonruimten=(
                ruimte.gedeeld_met_aantal_onzelfstandige_woonruimten or 1
            ),
        ).met_onderliggend(
            id="laadpalen",
            naam="Laadpalen",
            meeteenheid=Meeteenheid.stuks,
            hergebruik=True,
        )
        waardering.aantal = int(waardering.aantal or 0) + laadpalen
        waardering.punten = (
            PUNTEN_PER_LAADPAAL * Decimal(int(waardering.aantal)) / utils.deler(ruimte)
        )
        if log:
            logger.info(
                f"Eenheid ({eenheid.id}) heeft {waardering.aantal} {'laadpaal' if waardering.aantal == 1 else 'laadpalen'}: {waardering.punten} punten voor {Woningwaarderingstelselgroep.bijzondere_voorzieningen.naam}"
            )
