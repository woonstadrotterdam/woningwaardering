from datetime import date

from tests.input import meergezinswoning_van_71_m2, ruimte
from woningwaardering.stelsels.stelsel import Stelsel
from woningwaardering.stelsels.utils import meld_niet_meetellende_ruimte
from woningwaardering.stelsels.zelfstandige_woonruimten import Keuken
from woningwaardering.vera.referentiedata import (
    Ruimtedetailsoort,
    Woningwaarderingstelsel,
    Woningwaarderingstelselgroep,
)


def test_een_woningwaardering_meldt_de_niet_meetellende_ruimten_een_keer_per_stelselgroep(
    peildatum: date, logregels: list[str]
) -> None:
    """Binnen een woningwaardering staan alle ruimten die niet meetellen in één melding."""
    eenheid = meergezinswoning_van_71_m2(bouwjaar=2000)
    stelsel = Stelsel(
        Woningwaarderingstelsel.zelfstandige_woonruimten,
        peildatum=peildatum,
        stelselgroepen=[Keuken],
    )

    stelsel.waardeer(eenheid)

    niet_meetellend = [m for m in logregels if "niet mee voor Keuken" in m]
    assert niet_meetellend == [
        "Eenheid (meergezinswoning_van_71_m2): 14 ruimten tellen niet mee voor Keuken: "
        "'Balkon' (balkon), 'Technische ruimte' (technische_ruimte), "
        "'Schuur' (schuur), 'Badkamer' (badkamer), 'Woonkamer' (woonkamer), "
        "'Hal' (hal), 'Slaapkamer1' (slaapkamer1), 'Kast1' (kast1), "
        "'Meterruimte' (meterruimte), 'Kast2' (kast2), "
        "'Toiletruimte' (toiletruimte), 'Kast3' (kast3), "
        "'Slaapkamer2' (slaapkamer2), 'Kast4' (kast4)"
    ]


def test_buiten_een_woningwaardering_meldt_de_package_elke_ruimte_apart(
    logregels: list[str],
) -> None:
    """Zonder woningwaardering eromheen geeft elke ruimte die niet meetelt een eigen melding."""
    berging = ruimte(Ruimtedetailsoort.berging, naam="Berging")

    meld_niet_meetellende_ruimte(berging, Woningwaarderingstelselgroep.keuken)

    assert logregels == ["Ruimte 'Berging' (berging) telt niet mee voor Keuken"]
