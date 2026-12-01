from collections.abc import Iterator
from datetime import date

import pytest
from loguru import logger

from tests.input import meergezinswoning_van_71_m2, ruimte
from woningwaardering.stelsels.stelsel import Stelsel
from woningwaardering.stelsels.utils import meld_niet_meetellende_ruimte
from woningwaardering.stelsels.zelfstandige_woonruimten import Keuken
from woningwaardering.vera.referentiedata import (
    Ruimtedetailsoort,
    Woningwaarderingstelsel,
    Woningwaarderingstelselgroep,
)


@pytest.fixture
def debugmeldingen() -> Iterator[list[str]]:
    """Vangt de DEBUG-meldingen van de package op."""
    meldingen: list[str] = []
    logger.enable("woningwaardering")
    sink_id = logger.add(lambda bericht: meldingen.append(bericht.record["message"]))
    yield meldingen
    logger.remove(sink_id)
    logger.disable("woningwaardering")


def test_een_waardering_meldt_de_niet_meetellende_ruimten_een_keer_per_stelselgroep(
    peildatum: date, debugmeldingen: list[str]
) -> None:
    """Binnen een waardering staan alle ruimten die niet meetellen in één melding."""
    eenheid = meergezinswoning_van_71_m2(bouwjaar=2000)
    stelsel = Stelsel(
        Woningwaarderingstelsel.zelfstandige_woonruimten,
        peildatum=peildatum,
        stelselgroepen=[Keuken],
    )

    stelsel.waardeer(eenheid)

    niet_meetellend = [m for m in debugmeldingen if "niet mee voor Keuken" in m]
    aantal_geen_keuken = sum(
        1 for r in eenheid.ruimten or [] if r.detail_soort != Ruimtedetailsoort.keuken
    )
    assert niet_meetellend == [
        f"Eenheid ({eenheid.id}): {aantal_geen_keuken} ruimten tellen niet mee "
        "voor Keuken: "
        + ", ".join(
            f"'{r.naam}' ({r.id})"
            for r in eenheid.ruimten or []
            if r.detail_soort != Ruimtedetailsoort.keuken
        )
    ]


def test_buiten_een_waardering_meldt_de_package_elke_ruimte_apart(
    debugmeldingen: list[str],
) -> None:
    """Zonder waardering eromheen geeft elke ruimte die niet meetelt een eigen melding."""
    berging = ruimte(Ruimtedetailsoort.berging, naam="Berging")

    meld_niet_meetellende_ruimte(berging, Woningwaarderingstelselgroep.keuken)

    assert debugmeldingen == ["Ruimte 'Berging' (berging): telt niet mee voor Keuken"]
