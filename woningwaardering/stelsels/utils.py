import asyncio
import threading
import warnings
from collections.abc import Coroutine, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from importlib.resources import files
from typing import Any, Counter

import pandas as pd
import requests
from loguru import logger
from pydantic import BaseModel

from woningwaardering.vera.bvg.generated import (
    EenhedenEenheid,
    EenhedenEenheidadres,
    EenhedenRuimte,
    EenhedenWoonplaats,
    Referentiedata,
    WoningwaarderingResultatenWoningwaardering,
    WoningwaarderingResultatenWoningwaarderingCriterium,
    WoningwaarderingResultatenWoningwaarderingGroep,
)
from woningwaardering.vera.referentiedata import (
    Bouwkundigelementdetailsoort,
    Ruimtedetailsoort,
    Ruimtesoort,
    RuimtesoortReferentiedata,
)
from woningwaardering.vera.referentiedata.eenheidmonument import (
    Eenheidmonument,
    EenheidmonumentReferentiedata,
)
from woningwaardering.vera.utils import heeft_bouwkundig_element

# Detailsoorten die een zolderruimte zijn. Ze vallen onder dezelfde zolderregels:
# de classificatie als vertrek of overige ruimte (2.2.1.3) én de puntenaftrek voor een
# zolderruimte zonder vaste trap (2.2.2.3). Classificatie en correctie delen deze
# definitie, zodat ze niet uit elkaar kunnen lopen.
#
# Wettekst, Bijlage I onder A, toelichting rubriek 2: "Bij een zolder wordt daarnaast
# als voorwaarde gesteld dat het dak beschoten is en dat de zolderruimte via een tot
# woning behorende trap bereikbaar is. Indien aan deze voorwaarden niet is voldaan,
# tellen die ruimten bij de woningwaardering niet mee."
#
# De aannames over het dak en de trap, en de interpretatie van de detailsoorten,
# staan in de implementatietoelichting: zelfstandig onder 2.2.2.3, onzelfstandig
# onder 2.2.1.3.
ZOLDER_DETAIL_SOORTEN = frozenset(
    {
        Ruimtedetailsoort.zolder,
        Ruimtedetailsoort.zoldervertrek,
        Ruimtedetailsoort.vliering,
    }
)

ONDERSTEUNDE_PEILDATUM_VANAF = date(2026, 1, 1)
ONDERSTEUNDE_PEILDATUM_TOT = date(2027, 1, 1)


def controleer_peildatum(peildatum: date) -> None:
    """Controleer of de peildatum door deze packageversie wordt ondersteund.

    Deze packageversie implementeert alleen het woningwaarderingsstelsel van 2026.
    Omdat de toepassing van het stelsel aan kalenderjaren is gekoppeld (1.3.4), zou een
    peildatum buiten 2026 beleidsjaren mengen. Zo'n peildatum wordt daarom geweigerd.

    Args:
        peildatum (date): De peildatum van de waardering.

    Raises:
        ValueError: Wanneer de peildatum buiten 2026 valt.
    """
    if not ONDERSTEUNDE_PEILDATUM_VANAF <= peildatum < ONDERSTEUNDE_PEILDATUM_TOT:
        raise ValueError(
            f"Peildatum {peildatum} wordt niet ondersteund. "
            "De ondersteunde periode loopt van 01-01-2026 tot en met 31-12-2026"
        )


def heeft_vaste_trap(ruimte: EenhedenRuimte) -> bool:
    """Bepaalt of een zolderruimte via een vaste trap bereikbaar is.

    VERA omschrijft een `zolder` als een ruimte onder het dak met vaste trap. Voor een
    `zoldervertrek` noemt VERA geen trap; de package neemt ook daar een vaste trap aan.
    Alleen een `vlizotrap` zonder `trap` op de ruimte weerspreekt dat. Staan er zowel
    een `trap` als een `vlizotrap` op de ruimte, dan is de vaste trap leidend.

    Een `vliering` is volgens VERA een ruimte "zonder vaste trap". Die heeft alleen een
    vaste trap als er een `trap` op de ruimte staat.

    Args:
        ruimte (EenhedenRuimte): De zolderruimte om te beoordelen.

    Returns:
        bool: True wanneer de zolderruimte via een vaste trap bereikbaar is.
    """
    if heeft_bouwkundig_element(ruimte, Bouwkundigelementdetailsoort.trap):
        return True

    if ruimte.detail_soort == Ruimtedetailsoort.vliering:
        return False

    return not heeft_bouwkundig_element(ruimte, Bouwkundigelementdetailsoort.vlizotrap)


PDOK_LOCATIESERVER_ENDPOINT = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/free"

# Criterium-id-segment en naam van de sluitpost die het verschil tussen de som van
# de waarderingen en het stelselgroeptotaal opvangt.
AFRONDING_OP_KWARTPUNTEN_ID_SEGMENT = "afronding_op_kwartpunten"
AFRONDING_OP_KWARTPUNTEN_NAAM = "Afronding op kwartpunten"


def _gedeeld_met_deler(criterium_id: str | None) -> Decimal:
    """Bepaal waarmee een bruto ``aantal`` gedeeld moet worden (gedeeld-met-deler).

    Output slaat vaak het ongedeelde getal op (bijv. 10 m²) terwijl de
    gedeeld-met-lagen in de hiërarchie staan. De deler haal je uit de
    criterium-id: een pad-id met ``__``-segmenten. Elk segment
    ``gedeeld_met_{n}_…`` (adressen of onzelfstandige woonruimten) levert
    factor ``n``; meerdere lagen worden vermenigvuldigd (bijv. 4 × 10).
    Zonder ``gedeeld_met``-segment is de deler 1 (privé).
    """
    if criterium_id is None:
        return Decimal("1")
    product = Decimal("1")
    for part in criterium_id.split("__"):
        if part.startswith("gedeeld_met_"):
            getal = part[len("gedeeld_met_") :].split("_", 1)[0]
            try:
                product *= Decimal(getal)
            except InvalidOperation:
                continue
    return product


def _waardering_voor_criterium_id(
    criterium_id: str | None,
    waarderingen: list[WoningwaarderingResultatenWoningwaardering],
) -> WoningwaarderingResultatenWoningwaardering | None:
    if criterium_id is None:
        return None
    return next(
        (
            w
            for w in waarderingen
            if w.criterium is not None and w.criterium.id == criterium_id
        ),
        None,
    )


def _effectieve_aantal_bijdrage(
    waardering: WoningwaarderingResultatenWoningwaardering,
    waarderingen: list[WoningwaarderingResultatenWoningwaardering],
) -> Decimal | None:
    if waardering.aantal is None or waardering.criterium is None:
        return None

    bovenliggend = waardering.criterium.bovenliggende_criterium
    if bovenliggend is not None and bovenliggend.id is not None:
        parent = _waardering_voor_criterium_id(bovenliggend.id, waarderingen)
        if parent is not None and parent.aantal is not None:
            return None
        deler = _gedeeld_met_deler(waardering.criterium.id)
        return rond_af(Decimal(str(waardering.aantal)) / deler, decimalen=2)

    criterium_id = waardering.criterium.id or ""
    if criterium_id in criteriumsleutel_ids(waarderingen):
        if waardering.punten is not None:
            return rond_af(Decimal(str(waardering.aantal)), decimalen=2)
        return None

    return rond_af(Decimal(str(waardering.aantal)), decimalen=2)


def som_effectieve_aantal_waarderingen(
    waarderingen: list[WoningwaarderingResultatenWoningwaardering] | None,
) -> Decimal:
    """Som van effectieve hoeveelheden (o.a. gedeelde m² / gedeeld_met), zonder dubbele kop+kind."""
    bijdragen = [
        b
        for w in waarderingen or []
        if (b := _effectieve_aantal_bijdrage(w, waarderingen or [])) is not None
    ]
    if not bijdragen:
        return Decimal("0")
    return rond_af(sum(bijdragen), decimalen=2)


def rond_af(
    getal: float | None | Decimal, decimalen: int, rounding: str | None = ROUND_HALF_UP
) -> Decimal:
    """
    Rondt een getal af op een bepaald aantal decimalen volgens de standaard afrondingsregels (arithmetic).

    Args:
        getal (float | None | Decimal): Het getal om af te ronden.
        decimalen (int): Het aantal decimalen na de komma om op af te ronden.
        rounding (str | None, optional): Het type afrondingsregel. Default is ROUND_HALF_UP.

    Returns:
        Decimal: Het afgeronde getal.

    Raises:
        ValueError: als de input None is.
    """
    if getal is None:
        raise ValueError("Kan None niet afronden")
    return Decimal(str(getal)).quantize(Decimal(f"1e{-decimalen}"), rounding=rounding)


def rond_af_op_kwart(getal: float | None | Decimal) -> Decimal:
    """
    Rond een getal af op een kwart.

    Args:
        getal (float | None | Decimal): Het getal om af te ronden.

    Returns:
        Decimal: Het afgeronde getal.

    Raises:
        ValueError: als de input None is.
    """
    if getal is None:
        raise ValueError("Kan None niet afronden")
    kwart = Decimal("0.25")
    return (Decimal(getal) / kwart).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    ) * kwart


def parent_ids_met_onderliggende_punten(
    waarderingen: list[WoningwaarderingResultatenWoningwaardering] | None,
) -> set[str]:
    ids: set[str] = set()
    for waardering in waarderingen or []:
        if waardering.punten is None or waardering.criterium is None:
            continue
        bovenliggend = waardering.criterium.bovenliggende_criterium
        if bovenliggend is not None and bovenliggend.id is not None:
            ids.add(bovenliggend.id)
    return ids


def parent_ids_met_onderliggende_aantal(
    waarderingen: list[WoningwaarderingResultatenWoningwaardering] | None,
) -> set[str]:
    ids: set[str] = set()
    for waardering in waarderingen or []:
        if waardering.aantal is None or waardering.criterium is None:
            continue
        bovenliggend = waardering.criterium.bovenliggende_criterium
        if bovenliggend is not None and bovenliggend.id is not None:
            ids.add(bovenliggend.id)
    return ids


def criteriumsleutel_ids(
    waarderingen: list[WoningwaarderingResultatenWoningwaardering] | None,
) -> set[str]:
    """Ids die als bovenliggende criteriumsleutel in de waarderingen-graaf voorkomen."""
    return parent_ids_met_onderliggende_punten(
        waarderingen
    ) | parent_ids_met_onderliggende_aantal(waarderingen)


def som_punten_waarderingen(
    waarderingen: list[WoningwaarderingResultatenWoningwaardering] | None,
) -> Decimal:
    """Som van punten op waarderingen in een groep (zonder kwartafronding)."""
    if not waarderingen:
        return Decimal("0")
    return sum(
        (Decimal(str(w.punten)) for w in waarderingen if w.punten is not None),
        Decimal("0"),
    )


def voeg_stelselgroep_afronding_toe(
    groep: WoningwaarderingResultatenWoningwaarderingGroep,
    *,
    afgerond: Decimal,
    stelselgroep: Referentiedata,
) -> None:
    """Voeg een waardering Afronding op kwartpunten toe wanneer de som van de waarderingen afwijkt van de totaalpunten van de stelselgroep.

    Het stelselgroeptotaal is de som van de builder-punten, afgerond op een
    kwart punt (§2.1.4 / §2.1.6). De waarderingen staan in de output op twee
    decimalen; Afronding op kwartpunten sluit het verschil tussen dat totaal
    en de som van die getoonde waarderingen, zodat de puntenkolom optelt tot het
    totaal.

    Alleen voor groepen met minstens één puntdragende waardering (geen punt-loze m²-stelselgroepen).
    """
    waarderingen = groep.woningwaarderingen or []
    if not any(w.punten is not None for w in waarderingen):
        return

    delta = afgerond - som_punten_waarderingen(waarderingen)
    if delta == Decimal("0"):
        return

    if stelselgroep.name is None:
        raise ValueError(
            "Stelselgroep heeft geen naam voor de Afronding-op-kwartpunten-criterium-id"
        )

    afronding_id = f"{stelselgroep.name}__{AFRONDING_OP_KWARTPUNTEN_ID_SEGMENT}"
    groep.woningwaarderingen = [
        *waarderingen,
        WoningwaarderingResultatenWoningwaardering(
            criterium=WoningwaarderingResultatenWoningwaarderingCriterium(
                naam=AFRONDING_OP_KWARTPUNTEN_NAAM,
                id=afronding_id,
            ),
            punten=float(delta),
        ),
    ]


def vul_monumenten_aan(eenheid: EenhedenEenheid) -> EenhedenEenheid:
    """Vult `monumenten` aan als het veld niet is gespecificeerd.

    Is `monumenten` gespecificeerd, dan verandert de functie niets. Anders haalt de
    functie de monumentstatus op met de optionele package monumenten. Blijft de
    monumentstatus onbekend, dan volgt één `UserWarning` en krijgt de eenheid een
    lege lijst. Geeft de package monumenten een lijst met een warning, dan is de
    lijst mogelijk onvolledig: dan volgt één `UserWarning` en krijgt de eenheid die
    lijst.

    De eenheid krijgt de lijst pas na de warning. Maakt de standaardfilter van de
    warning een error, dan blijft `monumenten` dus `None`, en waarschuwt
    woningwaardering bij een volgende waardering opnieuw. Laat de gebruiker
    warnings toe, dan is `monumenten` na de eerste aanroep een lijst, en roept
    woningwaardering de package monumenten één keer per eenheid aan.

    Args:
        eenheid (EenhedenEenheid): De eenheid waarvoor de functie de monumentstatus bepaalt

    Returns:
        EenhedenEenheid: De eenheid, met een lijst in `monumenten` als geen warning
            een error werd
    """
    if eenheid.monumenten is not None:
        return eenheid

    niet_gespecificeerd = f"Eenheid ({eenheid.id}): 'monumenten' is niet gespecificeerd"
    specificeer = (
        "Specificeer 'monumenten', met een lege lijst als de eenheid geen "
        "monumentstatus heeft"
    )
    opslag_kan_ontbreken = "Een opslag voor een monument kan daardoor ontbreken."

    try:
        # Inline: monumenten is een optionele dependency (woningwaardering[monumenten]).
        from monumenten import MonumentenClient  # noqa: PLC0415
    except ImportError:
        warnings.warn(
            f"{niet_gespecificeerd} en de package 'monumenten' is niet geïnstalleerd. "
            f"{specificeer} Of installeer woningwaardering[monumenten]: dan haalt "
            "woningwaardering de monumentstatus zelf op",
            UserWarning,
        )
        eenheid.monumenten = []
        return eenheid

    bag_identificatie = (
        eenheid.adresseerbaar_object_basisregistratie.bag_identificatie
        if eenheid.adresseerbaar_object_basisregistratie is not None
        else None
    )
    if not bag_identificatie:
        warnings.warn(
            f"{niet_gespecificeerd} en de eenheid heeft geen BAG-identificatie om de "
            f"monumentstatus mee op te halen. {specificeer}",
            UserWarning,
        )
        eenheid.monumenten = []
        return eenheid

    logger.debug(
        f"Eenheid ({eenheid.id}): woningwaardering haalt de monumentstatus op met de "
        f"package 'monumenten' voor BAG-identificatie {bag_identificatie}"
    )
    monumenten, meldingen = _haal_monumentstatus_op(MonumentenClient, bag_identificatie)
    if monumenten is None:
        reden = (
            "; ".join(meldingen)
            or "de package gaf geen antwoord voor deze BAG-identificatie"
        )
        warnings.warn(
            f"{niet_gespecificeerd} en de package 'monumenten' kon de monumentstatus "
            f"niet bepalen: {reden}. Woningwaardering waardeert de eenheid zonder "
            f"monumentstatus. {opslag_kan_ontbreken} {specificeer}",
            UserWarning,
        )
        eenheid.monumenten = []
        return eenheid

    opgehaalde_monumenten: list[Referentiedata] = [
        EenheidmonumentReferentiedata(code=monument["code"], naam=monument["naam"])
        for monument in monumenten
        if monument["code"] != Eenheidmonument.rijksmonument.code
        or "RCE" in (monument.get("bron") or [])
    ]
    if meldingen:
        # Bijvoorbeeld de `GeenAdrespuntWarning`: zonder adrespunt in de BAG
        # controleert de package monumenten alleen het rijksmonument.
        warnings.warn(
            f"{niet_gespecificeerd} en de monumentstatus van de package 'monumenten' "
            f"is mogelijk onvolledig: {'; '.join(meldingen)}. {opslag_kan_ontbreken} "
            f"{specificeer}",
            UserWarning,
        )
    eenheid.monumenten = opgehaalde_monumenten
    logger.info(
        f"Eenheid ({eenheid.id}): monumentstatus opgehaald: "
        f"{', '.join(monument.naam or '' for monument in opgehaalde_monumenten) or 'geen'}"
    )
    return eenheid


def _draai_coroutine(coroutine: Coroutine[Any, Any, Any]) -> Any:
    """Draait een coroutine zoals `asyncio.run`, ook als de aanroeper al een event
    loop heeft.

    `asyncio.run` geeft een `RuntimeError` als in deze thread al een event loop
    draait, bijvoorbeeld in een async webserver of een notebook. Dan draait de
    coroutine in een aparte thread. De event loop van de aanroeper wacht tot de
    coroutine klaar is.

    Args:
        coroutine (Coroutine[Any, Any, Any]): De coroutine die moet draaien

    Returns:
        Any: Het resultaat van de coroutine
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coroutine).result()


# `warnings.catch_warnings` bewaart en herstelt de globale warning-filters. Lopen
# twee blokken in verschillende threads door elkaar, dan herstelt het laatste blok
# de filters van het eerste, en blijft de filter "always" voor de rest van het
# proces staan. De lock laat steeds één thread de package monumenten aanroepen.
_monumenten_lock = threading.Lock()


def _haal_monumentstatus_op(
    monumenten_client: Any, bag_identificatie: str
) -> tuple[list[dict[str, Any]] | None, list[str]]:
    """Geeft de monumenten van een verblijfsobject en de meldingen van de package
    monumenten.

    Args:
        monumenten_client (Any): De class `MonumentenClient` van de package monumenten
        bag_identificatie (str): De BAG-identificatie van het verblijfsobject

    Returns:
        tuple[list[dict[str, Any]] | None, list[str]]: De monumenten in VERA-vorm, of
            `None` als de package monumenten de monumentstatus niet kon bepalen. En de
            tekst van elke `UserWarning` van de package, of de reden van een mislukte
            aanroep
    """

    async def _verwerk() -> Any:
        async with monumenten_client() as client:
            return await client.process_from_list([bag_identificatie], to_vera=True)

    # De package monumenten geeft zelf een `UserWarning`, bijvoorbeeld als een bron
    # geen antwoord gaf. Met de standaardfilter van woningwaardering wordt die
    # warning een error. Deze functie vangt de warnings daarom op en geeft hun
    # tekst terug. Andere categorieën, zoals een `DeprecationWarning` van een
    # dependency, zeggen niets over de monumentstatus.
    with _monumenten_lock, warnings.catch_warnings(record=True) as opgevangen:
        warnings.simplefilter("always")
        try:
            antwoord = _draai_coroutine(_verwerk())
        except Exception as fout:
            return None, [f"de aanroep mislukte: {fout}"]

    meldingen = [
        str(melding.message)
        for melding in opgevangen
        if issubclass(melding.category, UserWarning)
    ]
    # De package monumenten geeft `None` als een bron geen antwoord gaf.
    return antwoord.get(bag_identificatie), meldingen


def weergavenaam(ruimte: EenhedenRuimte) -> str:
    """Criterium-naam van een ruimte: `naam`, anders `detail_soort.naam`, anders `id`.

    Ontbreken die alle drie, dan ``Naamloze ruimte``.
    """
    if ruimte.naam:
        return ruimte.naam
    if ruimte.detail_soort is not None and ruimte.detail_soort.naam:
        return ruimte.detail_soort.naam
    return ruimte.id or "Naamloze ruimte"


def criterium_id_voor_ruimte(ruimte: EenhedenRuimte) -> str:
    """Id-segment van een ruimte: `ruimte.id`, anders de weergavenaam in kleine letters met underscores."""
    if ruimte.id:
        return ruimte.id
    return weergavenaam(ruimte).lower().replace(" ", "_")


def normaliseer_ruimte_namen(eenheid: EenhedenEenheid) -> None:
    for ruimte in eenheid.ruimten or []:
        if not ruimte.naam:
            ruimte.naam = weergavenaam(ruimte)

    naam_counter = Counter(
        ruimte.naam for ruimte in eenheid.ruimten or [] if ruimte.naam
    )
    nummering_counter: Counter[str] = Counter()

    for ruimte in eenheid.ruimten or []:
        if ruimte.naam is not None and naam_counter[ruimte.naam] > 1:
            nummering_counter[ruimte.naam] += 1
            ruimte.naam = f"{ruimte.naam} {nummering_counter[ruimte.naam]}"


def waarschuw_dubbele_ids(instance: BaseModel) -> None:
    """
    Waarschuw bij dubbele, niet-lege id's binnen dezelfde lijst in dit Pydantic object.
    """
    for veld, veld_info in type(instance).model_fields.items():
        # Deprecated velden overslaan: getattr triggert anders een DeprecationWarning.
        if veld_info.deprecated:
            continue
        waarde = getattr(instance, veld, None)
        if isinstance(waarde, BaseModel):
            waarschuw_dubbele_ids(waarde)
        elif isinstance(waarde, list):
            items = [item for item in waarde if isinstance(item, BaseModel)]
            id_counter = Counter(
                id_waarde
                for item in items
                if (id_waarde := getattr(item, "id", None)) is not None
            )
            for id_waarde, aantal in id_counter.items():
                if aantal > 1:
                    warnings.warn(
                        f"Id '{id_waarde}' komt {aantal} keer voor in "
                        f"'{type(instance).__name__}.{veld}'",
                        UserWarning,
                    )
            for item in items:
                waarschuw_dubbele_ids(item)


_VERKEERSRUIMTE_DETAILSOORTEN = frozenset(
    {
        Ruimtedetailsoort.hal,
        Ruimtedetailsoort.overloop,
        Ruimtedetailsoort.entree,
        Ruimtedetailsoort.gang,
        Ruimtedetailsoort.trappenhuis,
        Ruimtedetailsoort.galerij,
        Ruimtedetailsoort.liftschacht,
    }
)

_ALTIJD_VERTREK_DETAIL_SOORTEN = frozenset(
    {
        Ruimtedetailsoort.keuken,
        Ruimtedetailsoort.badkamer,
        Ruimtedetailsoort.badkamer_met_toilet,
        Ruimtedetailsoort.doucheruimte,
    }
)

# Binnenruimten die op basis van `Ruimtesoort` en oppervlakte in rubriek 1 of 2 gewaardeerd mogen worden.
# De VERA-parent van een `Ruimtedetailsoort` bepaalt namelijk niet of het in rubriek 1 of 2 gewaardeerd mag worden:
# schacht, kast, meterruimte en technische_ruimte hebben parent overige_ruimten maar
# staan hier bewust niet. Een vliering staat hier ook niet: die volgt de zolderregels
# (zie `ZOLDER_DETAIL_SOORTEN`).
_VERTREK_OF_OVERIGE_DETAIL_SOORTEN = frozenset(
    {
        Ruimtedetailsoort.woonkamer,
        Ruimtedetailsoort.woon_en_of_slaapkamer,
        Ruimtedetailsoort.woonkamer_en_of_keuken,
        Ruimtedetailsoort.woon_en_of_slaapkamer_en_of_keuken,
        Ruimtedetailsoort.slaapkamer,
        Ruimtedetailsoort.overig_vertrek,
        Ruimtedetailsoort.bijkeuken,
        Ruimtedetailsoort.berging,
        Ruimtedetailsoort.bergruimte,
        Ruimtedetailsoort.wasruimte,
        Ruimtedetailsoort.kelder,
        Ruimtedetailsoort.serre,
        Ruimtedetailsoort.schuur,
        Ruimtedetailsoort.tussenkamer,
        Ruimtedetailsoort.containerruimte,
        Ruimtedetailsoort.recreatieruimte,
        Ruimtedetailsoort.overige_ruimte,
        Ruimtedetailsoort.toiletruimte,
        Ruimtedetailsoort.garage,
    }
)


def oppervlakte_verbonden_kasten(ruimte: EenhedenRuimte) -> Decimal:
    """Berekent de netto oppervlakte van verbonden vaste kasten voor een ruimte.

    §2.2.4 Kasten: de netto oppervlakte van een kast die in een vertrek uitkomt,
    telt mee bij de oppervlakte van dat vertrek. Kasten op verkeersruimten niet.
    """
    if (
        ruimte.detail_soort is None
        or ruimte.detail_soort in _VERKEERSRUIMTE_DETAILSOORTEN
    ):
        return Decimal("0")

    return sum(
        (
            Decimal(str(verbonden_ruimte.oppervlakte))
            for verbonden_ruimte in ruimte.verbonden_ruimten or []
            if verbonden_ruimte.detail_soort == Ruimtedetailsoort.kast
            and verbonden_ruimte.oppervlakte is not None
        ),
        start=Decimal("0"),
    )


def oppervlakte_inclusief_verbonden_kasten(ruimte: EenhedenRuimte) -> Decimal:
    """Geeft de oppervlakte van een ruimte inclusief meetellende verbonden kasten."""
    if ruimte.oppervlakte is None:
        return Decimal("0")

    return Decimal(str(ruimte.oppervlakte)) + oppervlakte_verbonden_kasten(ruimte)


def toe_te_rekenen_oppervlakte(ruimte: EenhedenRuimte) -> Decimal:
    """Oppervlakte die volgens rubriek 1, 2 of 4 aan de huurder is toe te rekenen.

    Per ruimte het toe te rekenen aantal: ``rond_af(m² inclusief kasten, 2) / deler``,
    waarbij ``deler`` het aantal onzelfstandige woonruimten is (of 1). Rubriek 9
    deelt niet de oppervlakten, maar het aantal punten / onzelfstandige woonruimten
    en adressen en kan daarom deze helper niet gebruiken.

    De som is het toe te rekenen totaal: rubriek 1 rondt dat af op hele m², rubriek 2
    vermenigvuldigt die afgeronde waarde met 0,75, rubriek 4 gebruikt de onafgeronde
    som.
    """
    deler = ruimte.gedeeld_met_aantal_onzelfstandige_woonruimten or 1
    return rond_af(
        oppervlakte_inclusief_verbonden_kasten(ruimte), decimalen=2
    ) / Decimal(str(deler))


def _vera_parent(
    detail_soort: Referentiedata | None,
) -> Referentiedata | None:
    """VERA-parent van een `Ruimtedetailsoort`.

    JSON vult `parent` niet (`exclude=True`); we zoeken de
    `Ruimtedetailsoort` op code.
    """
    if detail_soort is None:
        return None
    for ruimtedetailsoort in Ruimtedetailsoort:
        if ruimtedetailsoort == detail_soort:
            return ruimtedetailsoort.parent
    return None


def _is_vertrek_drempelfallback(
    aangeleverd: Referentiedata,
    resultaat: RuimtesoortReferentiedata | None,
    opp_met_kasten: Decimal,
) -> bool:
    """2.2.1.2: een vertrek onder de 4,00 m² valt terug op overige ruimte vanaf 2,00 m²."""
    return (
        aangeleverd == Ruimtesoort.vertrek
        and resultaat == Ruimtesoort.overige_ruimten
        and opp_met_kasten >= Decimal("2")
        and opp_met_kasten < Decimal("4")
    )


def _waarschuw_als_aangeleverde_soort_afwijkt(
    ruimte: EenhedenRuimte,
    resultaat: RuimtesoortReferentiedata | None,
    opp_met_kasten: Decimal,
) -> None:
    """UserWarning als de aangeleverde `Ruimtesoort` niet de WWS-classificatie is.

    Geen warning als de aangeleverde soort de VERA-parent van de detailsoort
    is: dat is juiste VERA-input, ook wanneer het WWS `None` of een andere
    rubriek geeft. Ook geen warning bij de oppervlakte-eis van 2.2.1.2: een
    vertrek van 2,00–4,00 m² wordt overige ruimte. En geen warning wanneer
    het resultaat `None` is, bijvoorbeeld omdat de detailsoort niet in
    `_VERTREK_OF_OVERIGE_DETAIL_SOORTEN` staat, de oppervlakte onder 2,00 m²
    blijft, of een garage met adressen wordt gedeeld.
    """
    aangeleverd = ruimte.soort
    if aangeleverd is None or aangeleverd == resultaat:
        return
    parent = _vera_parent(ruimte.detail_soort)
    if parent is not None and aangeleverd == parent:
        return
    if _is_vertrek_drempelfallback(aangeleverd, resultaat, opp_met_kasten):
        return
    if resultaat is None:
        return
    warnings.warn(
        f"Ruimte '{ruimte.naam}' ({ruimte.id}) is aangeleverd als "
        f"{aangeleverd.naam} maar wordt gewaardeerd als {resultaat.naam}",
        UserWarning,
    )


def _classificeer_ruimte(
    ruimte: EenhedenRuimte, opp_met_kasten: Decimal
) -> RuimtesoortReferentiedata | None:
    # 2.2.3 Verkeersruimten
    # Verkeersruimten zijn ruimten die bedoeld zijn voor het bereiken van een andere
    # ruimte en niet zijn bestemd om duurzaam in te verblijven. Verkeersruimten
    # krijgen geen punten voor hun oppervlakte in rubriek 1 of 2.
    if (
        ruimte.soort == Ruimtesoort.verkeersruimte
        or ruimte.detail_soort in _VERKEERSRUIMTE_DETAILSOORTEN
    ):
        return Ruimtesoort.verkeersruimte

    if (
        ruimte.detail_soort
        in [  # deze ruimten zijn sowieso buitenruimten
            Ruimtedetailsoort.atrium_en_of_patio,
            Ruimtedetailsoort.achtertuin,
            Ruimtedetailsoort.balkon,
            Ruimtedetailsoort.zijtuin,
            Ruimtedetailsoort.voortuin,
            Ruimtedetailsoort.dakterras,
            Ruimtedetailsoort.terras,
            Ruimtedetailsoort.tuin,
            Ruimtedetailsoort.tuin_rondom,
            Ruimtedetailsoort.loggia,
            Ruimtedetailsoort.overige_buitenruimte,
        ]
        or (  # privé parkeerplaatsen buiten zijn privé buitenruimten
            ruimte.detail_soort
            in [
                Ruimtedetailsoort.carport,
            ]
            and is_prive(ruimte)
        )
        or (
            ruimte.detail_soort == Ruimtedetailsoort.parkeerplaats
            and ruimte.soort == Ruimtesoort.buitenruimte
            and is_prive(ruimte)
        )
    ):
        return Ruimtesoort.buitenruimte

    # In afwijking van bovenstaande eisen is een ruimte die uitsluitend als keuken
    # dient en een badkamer of doucheruimte altijd een vertrek.
    if ruimte.detail_soort in _ALTIJD_VERTREK_DETAIL_SOORTEN:
        return Ruimtesoort.vertrek

    if ruimte.detail_soort == Ruimtedetailsoort.carport:
        return None

    if ruimte.detail_soort in ZOLDER_DETAIL_SOORTEN:
        # 2.2.1.3 Zolderruimte als vertrek
        # Om een zolderruimte als vertrek te kunnen aanmerken moet het dak beschoten zijn
        # en moet de ruimte via een vaste trap bereikbaar zijn. Alleen een
        # `zoldervertrek` voldoet volgens VERA aan de afwerkingseisen van een vertrek
        # (zie `ZOLDER_DETAIL_SOORTEN`). Daarnaast gelden de gewone vertrekeisen,
        # waaronder de minimale oppervlakte van 4,00 m² (2.2.1.2).
        if ruimte.soort == Ruimtesoort.vertrek:
            if ruimte.detail_soort != Ruimtedetailsoort.zoldervertrek:
                logger.debug(
                    f"Ruimte '{ruimte.naam}' ({ruimte.id}) is geen {Ruimtedetailsoort.zoldervertrek.naam} en kan daarom geen {Ruimtesoort.vertrek.naam} zijn: er wordt gekeken of de ruimte als {Ruimtesoort.overige_ruimten.naam} gewaardeerd kan worden"
                )
            elif heeft_vaste_trap(ruimte) and opp_met_kasten >= Decimal("4"):
                logger.debug(
                    f"Ruimte '{ruimte.naam}' ({ruimte.id}) is via een vaste trap bereikbaar: de ruimte wordt gewaardeerd als {Ruimtesoort.vertrek.naam}"
                )
                return Ruimtesoort.vertrek
            else:
                logger.debug(
                    f"Ruimte '{ruimte.naam}' ({ruimte.id}) voldoet niet aan de eisen voor {Ruimtesoort.vertrek.naam}: er wordt gekeken of de ruimte als {Ruimtesoort.overige_ruimten.naam} gewaardeerd kan worden"
                )

        # 2.2.2.3 Zolderruimte zonder vaste trap
        # Als een zolderruimte niet voldoet aan de vereisten voor waardering als een
        # 'vertrek', maar wel als overige ruimte kan worden aangemerkt, dan wordt de
        # ruimte als overige ruimte gewaardeerd. Een zolderruimte die als vertrek is
        # aangeleverd valt hier dus op terug, net zoals dat voor andere vertrekken
        # gebeurt die de minimale oppervlakte niet halen (2.2.1.2). De wettekst stelt
        # ook voor de waardering als overige ruimte twee voorwaarden: een beschoten dak
        # en een trap die bij de woning hoort (zie `ZOLDER_DETAIL_SOORTEN`). Een
        # vlizotrap is zo'n trap, met de puntenaftrek uit 2.2.2.3 als gevolg. Een
        # `vliering` heeft volgens VERA geen vaste trap: zonder `trap` of `vlizotrap`
        # telt ze niet mee.
        if ruimte.detail_soort == Ruimtedetailsoort.vliering and not (
            heeft_bouwkundig_element(ruimte, Bouwkundigelementdetailsoort.trap)
            or heeft_bouwkundig_element(ruimte, Bouwkundigelementdetailsoort.vlizotrap)
        ):
            logger.debug(
                f"Ruimte '{ruimte.naam}' ({ruimte.id}) is een "
                f"{Ruimtedetailsoort.vliering.naam} zonder trap of vlizotrap en "
                "wordt niet gewaardeerd"
            )
            return None

        if ruimte.soort in [Ruimtesoort.vertrek, Ruimtesoort.overige_ruimten]:
            if opp_met_kasten >= Decimal("2"):
                return Ruimtesoort.overige_ruimten

            logger.debug(
                f"Ruimte '{ruimte.naam}' ({ruimte.id}) voldoet niet aan de eisen voor "
                f"{Ruimtesoort.overige_ruimten.naam} (heeft een oppervlakte van minder "
                "dan 2,00 m²): de ruimte wordt niet gewaardeerd"
            )
        return None

    # 2.2.2.5: een privé-parkeerplaats binnen (`soort=overige_ruimten`) is
    # overige ruimte. Een parkeerplaats gedeeld met adressen is geen privé-
    # parkeerruimte en hoort in rubriek 10.
    if (
        ruimte.detail_soort == Ruimtedetailsoort.parkeerplaats
        and ruimte.soort == Ruimtesoort.overige_ruimten
        and not gedeeld_met_adressen(ruimte)
        and opp_met_kasten >= Decimal("2")
    ):
        return Ruimtesoort.overige_ruimten

    if ruimte.detail_soort == Ruimtedetailsoort.parkeerplaats:
        return None

    # 2.2.1.2 / 2.2.2.2: op deze lijst is de aangeleverde ruimtesoort leidend,
    # gecombineerd met de oppervlakte-eis.
    if ruimte.detail_soort in _VERTREK_OF_OVERIGE_DETAIL_SOORTEN:
        if ruimte.soort == Ruimtesoort.vertrek:
            if opp_met_kasten >= Decimal("4"):
                return Ruimtesoort.vertrek
            if opp_met_kasten >= Decimal("2"):
                return Ruimtesoort.overige_ruimten

        if ruimte.soort == Ruimtesoort.overige_ruimten:
            # 2.2.2.5: een privé-garage is overige ruimte. Een garage gedeeld met
            # adressen hoort in rubriek 10, niet in rubriek 2.
            if ruimte.detail_soort == Ruimtedetailsoort.garage and gedeeld_met_adressen(
                ruimte
            ):
                return None
            if opp_met_kasten >= Decimal("2"):
                return Ruimtesoort.overige_ruimten

    return None


# De classificatie per ruimte tijdens één woningwaardering. De sleutel is `id(ruimte)`. De
# waarde bevat ook de ruimte zelf: zo blijft de ruimte bestaan, en kan Python haar id
# niet aan een ander object geven zolang de cache bestaat.
_classificaties: ContextVar[
    dict[int, tuple[EenhedenRuimte, RuimtesoortReferentiedata | None]] | None
] = ContextVar("_classificaties", default=None)


@contextmanager
def onthoud_classificaties() -> Iterator[None]:
    """
    Onthoudt binnen dit blok de classificatie van elke ruimte.

    Meerdere stelselgroepen classificeren dezelfde ruimte. Binnen dit blok
    classificeert `classificeer_ruimte` elke ruimte één keer, en geeft hij de
    meldingen van de classificatie dus ook één keer. Is er al een blok actief, dan
    gebruikt dit blok dezelfde cache.
    """
    if _classificaties.get() is not None:
        yield
        return

    token = _classificaties.set({})
    try:
        yield
    finally:
        _classificaties.reset(token)


# De ruimten die niet meetellen, per stelselgroep, tijdens één blok van
# `verzamel_niet_meetellende_ruimten`.
_niet_meetellende_ruimten: ContextVar[dict[str, list[EenhedenRuimte]] | None] = (
    ContextVar("_niet_meetellende_ruimten", default=None)
)


@contextmanager
def verzamel_niet_meetellende_ruimten(eenheid: EenhedenEenheid) -> Iterator[None]:
    """
    Verzamelt binnen dit blok de ruimten die niet meetellen voor een stelselgroep.

    Aan het eind van het blok geeft de functie per stelselgroep één DEBUG-melding
    met alle ruimten die niet meetellen. Zonder dit blok meldt
    `meld_niet_meetellende_ruimte` elke ruimte apart.

    Args:
        eenheid (EenhedenEenheid): De eenheid die gewaardeerd wordt.

    Yields:
        None: Het blok waarin de ruimten verzameld worden.
    """
    token = _niet_meetellende_ruimten.set({})
    try:
        yield
        for stelselgroep_naam, ruimten in (
            _niet_meetellende_ruimten.get() or {}
        ).items():
            onderwerp = (
                "1 ruimte telt"
                if len(ruimten) == 1
                else f"{len(ruimten)} ruimten tellen"
            )
            logger.debug(
                f"Eenheid ({eenheid.id}): {onderwerp} niet mee voor {stelselgroep_naam}: "
                + ", ".join(f"'{ruimte.naam}' ({ruimte.id})" for ruimte in ruimten)
            )
    finally:
        _niet_meetellende_ruimten.reset(token)


def meld_niet_meetellende_ruimte(
    ruimte: EenhedenRuimte, stelselgroep: Referentiedata
) -> None:
    """
    Meldt dat een ruimte niet meetelt voor een stelselgroep, omdat de voorwaarde ontbreekt.

    Binnen `verzamel_niet_meetellende_ruimten` onthoudt de functie de ruimte voor
    één melding per stelselgroep. Daarbuiten geeft de functie direct een
    DEBUG-melding voor de ruimte.

    Args:
        ruimte (EenhedenRuimte): De ruimte die niet meetelt.
        stelselgroep (Referentiedata): De stelselgroep waarvoor de ruimte niet meetelt.
    """
    verzameling = _niet_meetellende_ruimten.get()
    if verzameling is None:
        logger.debug(
            f"Ruimte '{ruimte.naam}' ({ruimte.id}) telt niet mee voor {stelselgroep.naam}"
        )
        return
    verzameling.setdefault(str(stelselgroep.naam), []).append(ruimte)


# De ontbrekende velden van een ruimte met een warning tijdens één woningwaardering.
# De sleutel is `id(ruimte)` en het veld. De waarde is de ruimte zelf: zo blijft de
# ruimte bestaan, en kan Python haar id niet aan een ander object geven.
_ontbrekende_velden: ContextVar[dict[tuple[int, str], EenhedenRuimte] | None] = (
    ContextVar("_ontbrekende_velden", default=None)
)


@contextmanager
def onthoud_ontbrekende_velden() -> Iterator[None]:
    """
    Onthoudt binnen dit blok welke ontbrekende velden van een ruimte een warning kregen.

    Meerdere stelselgroepen controleren hetzelfde veld van dezelfde ruimte. Binnen
    dit blok geeft `meld_ontbrekend_veld` de warning één keer per ruimte en veld. Is
    er al een blok actief, dan gebruikt dit blok hetzelfde geheugen.
    """
    if _ontbrekende_velden.get() is not None:
        yield
        return

    token = _ontbrekende_velden.set({})
    try:
        yield
    finally:
        _ontbrekende_velden.reset(token)


def meld_ontbrekend_veld(ruimte: EenhedenRuimte, veld: str, gevolg: str) -> None:
    """
    Meldt een ontbrekend veld van een ruimte en het gevolg voor de stelselgroep.

    De warning "heeft geen <veld>" komt binnen `onthoud_ontbrekende_velden` één keer
    per ruimte en veld, en daarbuiten elke keer. De INFO-logregel met het gevolg
    komt altijd, en noemt ook de oorzaak: de warning staat misschien bij een
    andere stelselgroep.

    Args:
        ruimte (EenhedenRuimte): De ruimte waarvan het veld ontbreekt.
        veld (str): Het ontbrekende veld, bijvoorbeeld "detailsoort".
        gevolg (str): Het gevolg, als zin na de ruimte, bijvoorbeeld
            "telt niet mee voor Keuken".
    """
    gemeld = _ontbrekende_velden.get()
    sleutel = (id(ruimte), veld)
    if gemeld is None or sleutel not in gemeld:
        if gemeld is not None:
            gemeld[sleutel] = ruimte
        warnings.warn(
            f"Ruimte '{ruimte.naam}' ({ruimte.id}) heeft geen {veld}",
            UserWarning,
            stacklevel=2,
        )
    logger.info(
        f"Ruimte '{ruimte.naam}' ({ruimte.id}) {gevolg}, want de {veld} ontbreekt"
    )


def classificeer_ruimte(ruimte: EenhedenRuimte) -> RuimtesoortReferentiedata | None:
    """
    Classificeert de ruimte volgens het Woningwaarderingstelsel

    Binnen `onthoud_classificaties` classificeert de functie elke ruimte één keer.

    Args:
        ruimte (EenhedenRuimte): De ruimte die geclassificeerd moet worden.

    Returns:
        RuimtesoortReferentiedata | None: De classificatie van de ruimte volgens het Woningwaarderingstelsel.
            Geeft `None` terug als de ruimte niet kan worden gewaardeerd.
    """
    cache = _classificaties.get()
    if cache is not None and id(ruimte) in cache:
        return cache[id(ruimte)][1]

    resultaat = _classificeer_ruimte_zonder_cache(ruimte)
    if cache is not None:
        cache[id(ruimte)] = (ruimte, resultaat)
    return resultaat


def _eerste_ontbrekende_veld(**velden: object) -> str | None:
    """Geef de naam van het eerste veld zonder waarde, of None als elk veld een waarde heeft."""
    return next((naam for naam, waarde in velden.items() if waarde is None), None)


def _classificeer_ruimte_zonder_cache(
    ruimte: EenhedenRuimte,
) -> RuimtesoortReferentiedata | None:
    ontbrekend = _eerste_ontbrekende_veld(
        oppervlakte=ruimte.oppervlakte,
        soort=ruimte.soort,
        detailsoort=ruimte.detail_soort,
    )
    if ontbrekend is not None:
        meld_ontbrekend_veld(
            ruimte,
            ontbrekend,
            "kan niet worden geclassificeerd en telt niet mee als vertrek, overige ruimte of buitenruimte",
        )
        return None

    # §2.2.4 Kasten: kastoppervlakte telt mee voor drempeltoets van minimale oppervlakte voor vertrek/overige ruimte.
    opp_met_kasten = oppervlakte_inclusief_verbonden_kasten(ruimte)
    resultaat = _classificeer_ruimte(ruimte, opp_met_kasten)
    _waarschuw_als_aangeleverde_soort_afwijkt(ruimte, resultaat, opp_met_kasten)
    return resultaat


def voeg_oppervlakte_kasten_toe_aan_ruimte(ruimte: EenhedenRuimte) -> str:
    """
    Deze functie retourneert de naam van de ruimte inclusief het aantal verbonden
    kasten dat meetelt voor de oppervlaktewaardering.

    Args:
        ruimte (EenhedenRuimte): De ruimte waar kasten aan toegevoegd moeten worden.

    Returns:
        str: De naam van de ruimte inclusief het aantal meetellende kasten.
    """

    criterium_naam = weergavenaam(ruimte)

    # Van vaste kasten wordt de netto oppervlakte bepaald
    # en bij de oppervlakte van de betreffende ruimte opgeteld.
    # Een kast waarvan de deur uitkomt op een
    # verkeersruimte, wordt niet gewaardeerd
    if ruimte.detail_soort not in _VERKEERSRUIMTE_DETAILSOORTEN:
        ruimte_kasten = [
            verbonden_ruimte
            for verbonden_ruimte in ruimte.verbonden_ruimten or []
            if verbonden_ruimte.detail_soort is not None
            and verbonden_ruimte.detail_soort == Ruimtedetailsoort.kast
        ]

        aantal_ruimte_kasten = len(ruimte_kasten)

        if aantal_ruimte_kasten > 0:
            logger.debug(
                f"Ruimte '{ruimte.naam}' ({ruimte.id}): de netto oppervlakte van "
                f"{aantal_ruimte_kasten} verbonden "
                f"{'kast' if aantal_ruimte_kasten == 1 else 'kasten'} telt mee "
                "voor de oppervlaktewaardering"
            )

            criterium_naam = (
                f"{criterium_naam} (+{aantal_ruimte_kasten} "
                f"{'kast' if aantal_ruimte_kasten == 1 else 'kasten'})"
            )
    return criterium_naam


def gedeeld_met_adressen(ruimte: EenhedenRuimte) -> bool:
    """Geeft True terug als de ruimte gedeeld is met andere adressen"""
    return (
        ruimte.gedeeld_met_aantal_adressen is not None
        and ruimte.gedeeld_met_aantal_adressen >= 2
    )


def gedeeld_met_onzelfstandige_woonruimten(
    ruimte: EenhedenRuimte,
) -> bool:
    """Geeft True terug als de ruimte gedeeld is met andere onzelfstandige woonruimten"""
    return (
        ruimte.gedeeld_met_aantal_onzelfstandige_woonruimten is not None
        and ruimte.gedeeld_met_aantal_onzelfstandige_woonruimten >= 2
    )


def is_prive(ruimte: EenhedenRuimte) -> bool:
    """Geeft True terug als de ruimte niet gedeeld is.

    Een ruimte is privé wanneer het aantal adressen én het aantal onzelfstandige
    woonruimten allebei niet groter is dan 1. Ontbrekende aantallen worden als 1
    gelezen: geen deling.
    """
    return not gedeeld_met_adressen(
        ruimte
    ) and not gedeeld_met_onzelfstandige_woonruimten(ruimte)


def deler(ruimte: EenhedenRuimte) -> Decimal:
    """De deler waarmee de punten van een gedeelde ruimte worden verdeeld.

    Dit is het aantal adressen maal het aantal onzelfstandige woonruimten dat de
    ruimte deelt. Ontbrekende aantallen worden als 1 gelezen.
    `ZelfstandigeWoonruimten` maakt het aantal onzelfstandige woonruimten vooraf
    leeg, zodat dat stelsel alleen door het aantal adressen deelt.
    """
    return Decimal(
        (ruimte.gedeeld_met_aantal_adressen or 1)
        * (ruimte.gedeeld_met_aantal_onzelfstandige_woonruimten or 1)
    )


def _normaliseer_woonplaatsnaam(naam: str) -> str:
    return naam.strip().casefold()


def _formatteer_adresomschrijving(adres: EenhedenEenheidadres) -> str:
    return " ".join(
        filter(
            None,
            [
                adres.postcode,
                adres.huisnummer,
                adres.huisletter,
                adres.huisnummer_toevoeging,
            ],
        )
    )


def _woonplaatsnamen_komen_overeen(naam1: str, naam2: str) -> bool:
    return _normaliseer_woonplaatsnaam(naam1) == _normaliseer_woonplaatsnaam(naam2)


def _locatieserver_term(waarde: str) -> str:
    waarde = waarde.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{waarde}"'


def _adresdeel_komt_overeen(opgegeven: str | None, gevonden: Any) -> bool:
    return (opgegeven or "").casefold() == str(gevonden or "").casefold()


PDOK_LOCATIESERVER_MAX_ROWS = 100


def _zoek_adressen_bij_locatieserver(
    postcode: str, huisnummer: int
) -> list[dict[str, Any]]:
    """
    Zoekt bij de PDOK Locatieserver de adressen met de gegeven postcode en het
    gegeven huisnummer.

    Args:
        postcode (str): Postcode zonder spaties.
        huisnummer (int): Huisnummer.

    Returns:
        list[dict[str, Any]]: De gevonden adressen, elk met woonplaatscode en
            woonplaatsnaam en, indien aanwezig, huisletter en huisnummertoevoeging.
    """
    params: dict[str, str | int] = {
        "q": f"postcode:{_locatieserver_term(postcode)} AND huisnummer:{huisnummer}",
        "fq": "type:adres",
        "fl": "woonplaatscode,woonplaatsnaam,postcode,huisnummer,huisletter,huisnummertoevoeging",
        # De Locatieserver geeft maximaal 100 adressen terug. Liggen er meer op het
        # huisnummer, dan wordt de woonplaats bepaald op basis van deze 100.
        "rows": PDOK_LOCATIESERVER_MAX_ROWS,
    }
    response = requests.get(PDOK_LOCATIESERVER_ENDPOINT, params=params, timeout=5)
    response.raise_for_status()
    return [
        document
        for document in response.json().get("response", {}).get("docs", [])
        if document.get("woonplaatscode")
        and document.get("woonplaatsnaam")
        and _adresdeel_komt_overeen(postcode, document.get("postcode"))
        and document.get("huisnummer") == huisnummer
    ]


def get_woonplaats(adres: EenhedenEenheidadres) -> EenhedenWoonplaats | None:
    """
    Haalt de woonplaats op voor een gegeven adres.

    Als de BAG-woonplaatscode is opgegeven, wordt die gebruikt. Anders worden bij de
    PDOK Locatieserver de adressen op de postcode en het huisnummer opgehaald. Staat
    het adres met huisletter en huisnummertoevoeging daartussen, dan wordt de
    woonplaats van dat adres gebruikt. Zo niet, dan wordt de woonplaats bepaald op
    basis van alle gevonden adressen, mits die in dezelfde woonplaats liggen. Is
    alleen een woonplaatsnaam opgegeven en wijkt die af van de gevonden woonplaats,
    dan wordt None teruggegeven met een waarschuwing.

    Args:
        adres (EenhedenEenheidadres): Adres met woonplaats met woonplaatscode of postcode, huisnummer en optioneel huisletter en huisnummertoevoeging.

    Returns:
        EenhedenWoonplaats | None: de woonplaats,
                               of None als de gegevens niet gevonden kunnen worden.
    """
    if adres.woonplaats is not None and adres.woonplaats.code is not None:
        return adres.woonplaats

    if not adres.postcode or not adres.huisnummer:
        return None

    logger.debug("Woonplaats wordt opgehaald via de PDOK Locatieserver")

    # isdecimal en niet isnumeric: alleen dan kan int() het huisnummer lezen.
    if not adres.huisnummer.isdecimal():
        warnings.warn(
            f'Huisnummer "{adres.huisnummer}" moet numeriek zijn. Maak gebruik van de attributen huisnummer, huisnummerToevoeging en huisletter voor de nummeraanduiding'
        )
        return None

    postcode = adres.postcode.replace(" ", "")
    huisnummer = int(adres.huisnummer)

    try:
        adressen = _zoek_adressen_bij_locatieserver(postcode, huisnummer)
    except requests.RequestException as e:
        warnings.warn(f"Fout bij het ophalen van woonplaatsdata: {e}", UserWarning)
        return None

    exacte_adressen = [
        document
        for document in adressen
        if _adresdeel_komt_overeen(adres.huisletter, document.get("huisletter"))
        and _adresdeel_komt_overeen(
            adres.huisnummer_toevoeging, document.get("huisnummertoevoeging")
        )
    ]
    if not exacte_adressen:
        # Het doel is de woonplaats, niet het exacte adres. Wordt het adres niet
        # gevonden met huisletter en huisnummertoevoeging, dan volstaat het
        # huisnummer, mits alle gevonden adressen op dat huisnummer in dezelfde
        # woonplaats liggen.
        logger.debug(
            f"Adres {_formatteer_adresomschrijving(adres)} niet gevonden met "
            f"huisletter en huisnummertoevoeging; woonplaats wordt bepaald op "
            f"basis van postcode en huisnummer"
        )

    woonplaatsen = {
        (str(document["woonplaatscode"]), str(document["woonplaatsnaam"]))
        for document in exacte_adressen or adressen
    }
    if len(woonplaatsen) != 1:
        return None

    code, naam = next(iter(woonplaatsen))
    woonplaats_pdok = EenhedenWoonplaats(code=code, naam=naam)
    if (
        adres.woonplaats
        and adres.woonplaats.naam
        and not _woonplaatsnamen_komen_overeen(adres.woonplaats.naam, naam)
    ):
        warnings.warn(
            f"Woonplaats {naam} is gevonden voor adres "
            f"{_formatteer_adresomschrijving(adres)}, terwijl woonplaats "
            f"{adres.woonplaats.naam} is opgegeven. Kan geen woonplaats "
            f"bepalen voor de waardering",
            UserWarning,
        )
        return None
    return woonplaats_pdok


def get_corop_voor_woonplaats(woonplaats_code: str) -> dict[str, str] | None:
    """
    Haalt het COROP-gebied op voor een gegeven woonplaatscode.

    Args:
        woonplaats_code (str): De code van de woonplaats.

    Returns:
        dict[str, str] | None: Een dictionary met 'code' en 'naam' van het COROP-gebied,
                               of None als de gegevens niet gevonden kunnen worden.
    """
    data = pd.read_csv(
        str(files("woningwaardering").joinpath("data/corop/corop.generated.csv")),
        dtype={"Woonplaatscode": str, "Gemeentecode": str, "COROP-gebiedcode": str},
    )

    woonplaats_dataframe = data[data["Woonplaatscode"] == woonplaats_code.lstrip("WP")]

    if woonplaats_dataframe.empty:
        return None

    resultaat = woonplaats_dataframe.iloc[0]

    return {"code": resultaat["COROP-gebiedcode"], "naam": resultaat["COROP-gebied"]}
