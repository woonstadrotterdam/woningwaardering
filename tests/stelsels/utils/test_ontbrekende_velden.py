import json
import warnings
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from tests.input import meergezinswoning_van_71_m2, ruimte
from woningwaardering import Woningwaardering
from woningwaardering.stelsels.utils import meld_ontbrekend_veld
from woningwaardering.vera.bvg.generated import EenhedenEenheid
from woningwaardering.vera.referentiedata import (
    Ruimtedetailsoort,
    Woningwaarderingstelsel,
)

MODELLEN = Path(__file__).parents[1] / "modellen"


@pytest.mark.parametrize(
    "pad",
    [
        MODELLEN / "zelfstandige_woonruimten/12006000004.json",
        MODELLEN / "onzelfstandige_woonruimten/15004000185.json",
    ],
    ids=lambda pad: pad.stem,
)
@pytest.mark.parametrize("veld", ["soort", "detailSoort", "oppervlakte"])
def test_een_woningwaardering_geeft_een_warning_over_een_ontbrekend_veld_een_keer(
    pad: Path, veld: str, peildatum: date
) -> None:
    """Meer stelselgroepen controleren hetzelfde veld, maar de warning komt één keer.

    De test haalt het veld weg bij één ruimte tegelijk. De norm staat in
    docs/voor-ontwikkelaars/logging.md.
    """
    model = json.loads(pad.read_text())

    for index, invoer in enumerate(model["ruimten"]):
        if invoer.get(veld) is None:
            continue
        zonder_veld = json.loads(pad.read_text())
        zonder_veld["ruimten"][index].pop(veld)
        eenheid = EenhedenEenheid.model_validate(zonder_veld)

        with warnings.catch_warnings(record=True) as gevangen:
            warnings.simplefilter("always")
            Woningwaardering(peildatum=peildatum).waardeer(eenheid)

        herhaald = {
            tekst: aantal
            for tekst, aantal in Counter(str(w.message) for w in gevangen).items()
            if aantal > 1
        }
        assert herhaald == {}, invoer["id"]


def test_elke_stelselgroep_noemt_de_oorzaak_als_de_warning_een_keer_komt(
    peildatum: date, logregels: list[str]
) -> None:
    """Een keuken zonder detailsoort geeft één warning en per stelselgroep een INFO-logregel met de oorzaak."""
    eenheid = meergezinswoning_van_71_m2(bouwjaar=2000)
    eenheid.woningwaarderingstelsel = Woningwaarderingstelsel.zelfstandige_woonruimten
    keuken = next(
        r for r in eenheid.ruimten or [] if r.detail_soort == Ruimtedetailsoort.keuken
    )
    keuken.detail_soort = None
    voorvoegsel = f"Ruimte '{keuken.naam}' ({keuken.id})"

    with warnings.catch_warnings(record=True) as gevangen:
        warnings.simplefilter("always")
        Woningwaardering(peildatum=peildatum).waardeer(eenheid)

    assert [str(w.message) for w in gevangen if voorvoegsel in str(w.message)] == [
        f"Ruimte '{keuken.naam}' ({keuken.id}) heeft geen detailsoort"
    ]
    assert [regel for regel in logregels if voorvoegsel in regel] == [
        f"Ruimte '{keuken.naam}' ({keuken.id}) kan niet worden geclassificeerd en telt niet mee als vertrek, overige ruimte of buitenruimte, want de detailsoort ontbreekt",
        f"Ruimte '{keuken.naam}' ({keuken.id}) telt niet mee voor Keuken, want de detailsoort ontbreekt",
        f"Ruimte '{keuken.naam}' ({keuken.id}) telt niet mee voor Sanitair, want de detailsoort ontbreekt",
        f"Ruimte '{keuken.naam}' ({keuken.id}) telt niet mee voor Gemeenschappelijke parkeerruimten, want de detailsoort ontbreekt",
    ]


def test_buiten_een_woningwaardering_geeft_elke_melding_een_warning(
    logregels: list[str],
) -> None:
    """Zonder woningwaardering eromheen geeft elke melding van een ontbrekend veld een warning."""
    berging = ruimte(Ruimtedetailsoort.berging, naam="Berging")

    with warnings.catch_warnings(record=True) as gevangen:
        warnings.simplefilter("always")
        meld_ontbrekend_veld(berging, "oppervlakte", "telt niet mee voor Keuken")
        meld_ontbrekend_veld(berging, "oppervlakte", "telt niet mee voor Sanitair")

    assert [str(w.message) for w in gevangen] == [
        "Ruimte 'Berging' (berging) heeft geen oppervlakte",
        "Ruimte 'Berging' (berging) heeft geen oppervlakte",
    ]
    assert logregels == [
        "Ruimte 'Berging' (berging) telt niet mee voor Keuken, want de oppervlakte ontbreekt",
        "Ruimte 'Berging' (berging) telt niet mee voor Sanitair, want de oppervlakte ontbreekt",
    ]
