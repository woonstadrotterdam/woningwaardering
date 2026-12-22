import warnings
from datetime import date

import pytest

from tests.input import meergezinswoning_van_71_m2, ruimte
from woningwaardering.stelsels import ZelfstandigeWoonruimten
from woningwaardering.stelsels.utils import classificeer_ruimte
from woningwaardering.vera.bvg.generated import (
    BouwkundigElementenBouwkundigElement,
    EenhedenEenheid,
    EenhedenRuimte,
    Referentiedata,
)
from woningwaardering.vera.referentiedata import (
    Bouwkundigelementdetailsoort,
    Bouwkundigelementsoort,
    Ruimtedetailsoort,
    Ruimtesoort,
)

TRAP = BouwkundigElementenBouwkundigElement(
    soort=Bouwkundigelementsoort.voorziening,
    detail_soort=Bouwkundigelementdetailsoort.trap,
)
VLIZOTRAP = BouwkundigElementenBouwkundigElement(
    soort=Bouwkundigelementsoort.voorziening,
    detail_soort=Bouwkundigelementdetailsoort.vlizotrap,
)


def maak_zolder(
    soort,
    oppervlakte,
    bouwkundige_elementen=None,
    detail_soort=Ruimtedetailsoort.zolder,
):
    return EenhedenRuimte(
        id="Space_1",
        naam="Zolder",
        soort=soort,
        detail_soort=detail_soort,
        oppervlakte=oppervlakte,
        bouwkundige_elementen=bouwkundige_elementen or [],
    )


def maak_ruimte(
    soort,
    detail_soort,
    oppervlakte,
    *,
    naam="Ruimte",
    id="Space_1",
    gedeeld_met_aantal_adressen=None,
):
    return EenhedenRuimte(
        id=id,
        naam=naam,
        soort=soort,
        detail_soort=detail_soort,
        oppervlakte=oppervlakte,
        gedeeld_met_aantal_adressen=gedeeld_met_aantal_adressen,
    )


def classificeer(ruimte, *, verwacht_soort_warning: bool = False):
    """Classificeer en toets de soort-mismatch-warning zonder de error-filter.

    De package promoveert `UserWarning` tot error. Binnen deze helper zetten we
    dat terug naar `always`, zodat we zowel het resultaat als de warning kunnen
    toetsen.
    """
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", UserWarning)
        resultaat = classificeer_ruimte(ruimte)

    soort_warnings = [
        w
        for w in caught
        if issubclass(w.category, UserWarning) and "aangeleverd als" in str(w.message)
    ]
    if verwacht_soort_warning:
        assert soort_warnings, "Verwachte UserWarning omdat soort ≠ classificatie"
    else:
        assert not soort_warnings, (
            f"Geen soort-mismatch-warning verwacht, kreeg: "
            f"{[str(w.message) for w in soort_warnings]}"
        )
    return resultaat


@pytest.mark.parametrize(
    "oppervlakte,bouwkundige_elementen,verwacht,verwacht_soort_warning",
    [
        # 2.2.1.3: een zoldervertrek voldoet aan de afwerkingseisen en gaat er op grond
        # van de detailsoort van uit dat er een vaste trap is. Vanaf 4 m² is het een
        # vertrek, ook wanneer de trap niet apart gemodelleerd is.
        (10, [], Ruimtesoort.vertrek, False),
        (10, [TRAP], Ruimtesoort.vertrek, False),
        (4, [TRAP], Ruimtesoort.vertrek, False),
        # Een vlizotrap weerspreekt de vaste trap uit de detailsoort: geen vertrek, maar
        # wel bereikbaar en daarmee een overige ruimte. `soort=vertrek` is de VERA-parent
        # van `zoldervertrek` → geen warning.
        (10, [VLIZOTRAP], Ruimtesoort.overige_ruimten, False),
        # Een expliciete vaste trap wint van een vlizotrap.
        (10, [TRAP, VLIZOTRAP], Ruimtesoort.vertrek, False),
        # 2.2.1.2: onder de 4 m² valt de zolder terug op de eisen van een overige
        # ruimte, net als andere vertrekken die de minimale oppervlakte niet halen.
        (3.99, [TRAP], Ruimtesoort.overige_ruimten, False),
        (2, [TRAP], Ruimtesoort.overige_ruimten, False),
        # Onder de 2 m² voldoet de zolder aan geen van beide rubrieken. Geen warning:
        # de classificatie is `None`.
        (1.99, [TRAP], None, False),
        (1.99, [VLIZOTRAP], None, False),
        (1.99, [], None, False),
    ],
)
def test_classificeer_ruimte_zoldervertrek_als_vertrek_aangeleverd(
    oppervlakte, bouwkundige_elementen, verwacht, verwacht_soort_warning
):
    ruimte = maak_zolder(
        Ruimtesoort.vertrek,
        oppervlakte,
        bouwkundige_elementen,
        detail_soort=Ruimtedetailsoort.zoldervertrek,
    )

    assert (
        classificeer(ruimte, verwacht_soort_warning=verwacht_soort_warning) == verwacht
    )


@pytest.mark.parametrize(
    "oppervlakte,bouwkundige_elementen,verwacht,verwacht_soort_warning",
    [
        (10, [], Ruimtesoort.overige_ruimten, True),
        (10, [TRAP], Ruimtesoort.overige_ruimten, True),
        (10, [VLIZOTRAP], Ruimtesoort.overige_ruimten, True),
        (4, [TRAP], Ruimtesoort.overige_ruimten, True),
        (2, [TRAP], Ruimtesoort.overige_ruimten, False),
        (1.99, [TRAP], None, False),
    ],
)
def test_classificeer_ruimte_zolder_als_vertrek_aangeleverd_wordt_overige_ruimte(
    oppervlakte, bouwkundige_elementen, verwacht, verwacht_soort_warning
):
    """2.2.1.3: een `zolder` voldoet volgens VERA niet aan de afwerkingseisen.

    De VERA-definitie van `zolder` is een ruimte "die qua oppervlakte en stahoogte
    geschikt is om als vertrek te worden gekwalificeerd, maar die niet voldoet aan de
    afwerkingseisen". Onze interpretatie: een `zolder` voldoet niet aan de
    afwerkingseisen van een vertrek en is daarom nooit een vertrek, ook niet met een
    vaste trap en ruim voldoende oppervlakte. Dat betekent niet dat het dak niet
    beschoten is: de `zolder` telt mee als overige ruimte. Vanaf 4 m² is dat geen
    4 m²-fallback, dus warning.
    """
    ruimte = maak_zolder(Ruimtesoort.vertrek, oppervlakte, bouwkundige_elementen)

    assert (
        classificeer(ruimte, verwacht_soort_warning=verwacht_soort_warning) == verwacht
    )


@pytest.mark.parametrize(
    "detail_soort", [Ruimtedetailsoort.zolder, Ruimtedetailsoort.zoldervertrek]
)
@pytest.mark.parametrize(
    "oppervlakte,bouwkundige_elementen,verwacht",
    [
        (10, [], Ruimtesoort.overige_ruimten),
        (10, [TRAP], Ruimtesoort.overige_ruimten),
        (10, [VLIZOTRAP], Ruimtesoort.overige_ruimten),
        (2, [VLIZOTRAP], Ruimtesoort.overige_ruimten),
        (1.99, [TRAP], None),
    ],
)
def test_classificeer_ruimte_zolder_als_overige_ruimte_aangeleverd(
    detail_soort, oppervlakte, bouwkundige_elementen, verwacht
):
    ruimte = maak_zolder(
        Ruimtesoort.overige_ruimten,
        oppervlakte,
        bouwkundige_elementen,
        detail_soort=detail_soort,
    )

    assert classificeer(ruimte) == verwacht


def test_classificeer_ruimte_zoldervertrek_als_vertrek_zonder_trap_element_waarschuwt_niet():
    """De detailsoort draagt de trap: een ontbrekend trap-element is geen incomplete input."""
    ruimte = maak_zolder(
        Ruimtesoort.vertrek,
        10,
        [],
        detail_soort=Ruimtedetailsoort.zoldervertrek,
    )

    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        assert classificeer_ruimte(ruimte) == Ruimtesoort.vertrek


def test_classificeer_ruimte_zoldervertrek_als_overige_ruimte_wordt_nooit_vertrek():
    """De aangeleverde ruimtesoort is leidend: een overige ruimte wordt nooit opgewaardeerd.

    2.2.1.2: "Een ruimte dient `Ruimtesoort` `vertrek` te hebben om in aanmerking te
    komen voor een waardering in de rubriek 'Oppervlakte van vertrekken'."
    """
    ruimte = maak_zolder(
        Ruimtesoort.overige_ruimten,
        10,
        [TRAP],
        detail_soort=Ruimtedetailsoort.zoldervertrek,
    )

    assert classificeer(ruimte) == Ruimtesoort.overige_ruimten


def _uitkomst_met_soort_warning(ruimte):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", UserWarning)
        resultaat = classificeer_ruimte(ruimte)

    soort_warning = any(
        issubclass(w.category, UserWarning) and "aangeleverd als" in str(w.message)
        for w in caught
    )
    return resultaat, soort_warning


@pytest.mark.parametrize(
    "soort",
    [
        pytest.param(Ruimtesoort.vertrek, id="als_vertrek_aangeleverd"),
        pytest.param(Ruimtesoort.overige_ruimten, id="als_overige_ruimte_aangeleverd"),
    ],
)
@pytest.mark.parametrize(
    "bouwkundige_elementen",
    [
        pytest.param([TRAP], id="trap"),
        pytest.param([VLIZOTRAP], id="vlizotrap"),
        pytest.param([TRAP, VLIZOTRAP], id="trap_en_vlizotrap"),
    ],
)
@pytest.mark.parametrize(
    "oppervlakte",
    [
        pytest.param(10, id="10m2"),
        pytest.param(4, id="precies_4m2"),
        pytest.param(3.99, id="onder_4m2"),
        pytest.param(2, id="precies_2m2"),
        pytest.param(1.99, id="onder_2m2"),
    ],
)
def test_classificeer_ruimte_vliering_met_trap_element_volgt_de_zolder(
    soort, bouwkundige_elementen, oppervlakte
):
    """Een `vliering` met een `trap` of `vlizotrap` classificeert als een `zolder` met dezelfde elementen.

    Onze interpretatie: de VERA-omschrijving sluit een `vliering` uit als vertrek,
    maar niet als overige ruimte. De `vliering` volgt dan de zolderregels, ook bij
    de soort-mismatch-warning.
    """
    vliering = maak_zolder(
        soort,
        oppervlakte,
        bouwkundige_elementen,
        detail_soort=Ruimtedetailsoort.vliering,
    )
    zolder = maak_zolder(soort, oppervlakte, bouwkundige_elementen)

    assert _uitkomst_met_soort_warning(vliering) == _uitkomst_met_soort_warning(zolder)


@pytest.mark.parametrize(
    "soort",
    [
        pytest.param(Ruimtesoort.vertrek, id="als_vertrek_aangeleverd"),
        pytest.param(Ruimtesoort.overige_ruimten, id="als_overige_ruimte_aangeleverd"),
    ],
)
def test_classificeer_ruimte_vliering_zonder_trap_element_is_none_zonder_warning(soort):
    """Een `vliering` zonder `trap` en `vlizotrap` telt niet mee, zonder warning.

    VERA omschrijft een `vliering` als een ruimte "zonder vaste trap". Zonder
    trap-element zegt de input niet of er een trap is die bij de woning hoort.
    """
    ruimte = maak_zolder(soort, 10, [], detail_soort=Ruimtedetailsoort.vliering)

    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        assert classificeer_ruimte(ruimte) is None


def test_classificeer_ruimte_garage_gedeeld_als_overige_is_none_zonder_warning():
    """VERA-parent van garage is overige ruimte: gedeeld is geen foute input."""
    ruimte = maak_ruimte(
        Ruimtesoort.overige_ruimten,
        Ruimtedetailsoort.garage,
        20,
        naam="Garage",
        gedeeld_met_aantal_adressen=4,
    )
    assert classificeer(ruimte) is None


def test_classificeer_ruimte_garage_gedeeld_als_vertrek_is_vertrek():
    ruimte = maak_ruimte(
        Ruimtesoort.vertrek,
        Ruimtedetailsoort.garage,
        20,
        naam="Garage",
        gedeeld_met_aantal_adressen=4,
    )
    assert classificeer(ruimte) == Ruimtesoort.vertrek


@pytest.mark.parametrize(
    "detail_soort",
    [
        Ruimtedetailsoort.gang,
        Ruimtedetailsoort.hal,
        Ruimtedetailsoort.overloop,
        Ruimtedetailsoort.entree,
        Ruimtedetailsoort.trappenhuis,
        Ruimtedetailsoort.galerij,
        Ruimtedetailsoort.liftschacht,
    ],
)
def test_classificeer_ruimte_verkeersruimte_detailsoort_dwingt_categorie(detail_soort):
    ruimte = maak_ruimte(Ruimtesoort.vertrek, detail_soort, 4.5, naam="Gang")
    assert (
        classificeer(ruimte, verwacht_soort_warning=True) == Ruimtesoort.verkeersruimte
    )


def test_classificeer_ruimte_verkeersruimte_met_passende_soort_waarschuwt_niet():
    ruimte = maak_ruimte(
        Ruimtesoort.verkeersruimte, Ruimtedetailsoort.gang, 4.5, naam="Gang"
    )
    assert classificeer(ruimte) == Ruimtesoort.verkeersruimte


def test_classificeer_ruimte_keuken_als_overige_ruimte_is_vertrek_met_warning():
    ruimte = maak_ruimte(
        Ruimtesoort.overige_ruimten, Ruimtedetailsoort.keuken, 6, naam="Keuken"
    )
    assert classificeer(ruimte, verwacht_soort_warning=True) == Ruimtesoort.vertrek


def test_classificeer_ruimte_keuken_als_vertrek_waarschuwt_niet():
    ruimte = maak_ruimte(
        Ruimtesoort.vertrek, Ruimtedetailsoort.keuken, 6, naam="Keuken"
    )
    assert classificeer(ruimte) == Ruimtesoort.vertrek


@pytest.mark.parametrize(
    "detail_soort",
    [
        Ruimtedetailsoort.schacht,
        Ruimtedetailsoort.kast,
        Ruimtedetailsoort.meterruimte,
        Ruimtedetailsoort.technische_ruimte,
    ],
)
@pytest.mark.parametrize(
    "soort",
    [Ruimtesoort.vertrek, Ruimtesoort.overige_ruimten],
)
def test_classificeer_ruimte_niet_op_allowlist_is_none_zonder_warning(
    detail_soort, soort
):
    ruimte = maak_ruimte(soort, detail_soort, 4.2, naam=detail_soort.naam)
    assert classificeer(ruimte) is None


@pytest.mark.parametrize(
    "detail_soort",
    [
        Ruimtedetailsoort.parkeerplek_in_inpandige_afgesloten_parkeergarage,
        Ruimtedetailsoort.parkeerplek_in_uitpandige_afgesloten_parkeergarage,
        Ruimtedetailsoort.parkeerplek_buiten_met_dak_behorend_bij_complex,
        Ruimtedetailsoort.parkeerplek_buiten_behorend_bij_complex,
    ],
)
@pytest.mark.parametrize(
    "soort",
    [Ruimtesoort.vertrek, Ruimtesoort.overige_ruimten],
)
def test_classificeer_ruimte_parkeertype_nooit_vertrek_of_overige(detail_soort, soort):
    ruimte = maak_ruimte(soort, detail_soort, 12, naam="Parkeerplek")
    assert classificeer(ruimte) is None


def test_classificeer_ruimte_parkeertype_als_gemeenschappelijk_waarschuwt_niet():
    """Parkeer-types in rubriek 10 hebben vaak `soort=GEM`; dat is geen rubriek 1/2-claim."""
    ruimte = maak_ruimte(
        Ruimtesoort.gemeenschappelijke_ruimten_en_voorzieningen,
        Ruimtedetailsoort.parkeerplek_in_inpandige_afgesloten_parkeergarage,
        12,
        naam="Parkeerplek",
    )
    assert classificeer(ruimte) is None


def test_classificeer_ruimte_toiletruimte_json_zonder_parent_waarschuwt_niet():
    """JSON vult `parent` niet; `_vera_parent` zoekt het enumlid op code."""
    ruimte = EenhedenRuimte(
        id="Space_1",
        naam="Toiletruimte",
        soort=Ruimtesoort.overige_ruimten,
        detail_soort=Referentiedata(code="TOI", naam="Toiletruimte"),
        oppervlakte=2.5,
    )
    assert classificeer(ruimte) == Ruimtesoort.overige_ruimten


def test_classificeer_ruimte_balkon_als_vertrek_is_buitenruimte_met_warning():
    ruimte = maak_ruimte(
        Ruimtesoort.vertrek, Ruimtedetailsoort.balkon, 6, naam="Balkon"
    )
    assert classificeer(ruimte, verwacht_soort_warning=True) == Ruimtesoort.buitenruimte


def _soort_warnings_per_woningwaardering(
    stelsel: ZelfstandigeWoonruimten, eenheid: EenhedenEenheid
) -> list[str]:
    """Waardeer de eenheid en geef de soort-mismatch-warnings van die woningwaardering."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", UserWarning)
        stelsel.waardeer(eenheid)
    return [str(w.message) for w in caught if "aangeleverd als" in str(w.message)]


def test_binnen_een_woningwaardering_classificeert_de_package_een_ruimte_een_keer(
    peildatum: date,
) -> None:
    """Binnen één woningwaardering geeft de classificatie van een ruimte haar warning één keer.

    Ook met de filter `always`, terwijl meerdere stelselgroepen de ruimte classificeren.
    """
    eenheid = meergezinswoning_van_71_m2(bouwjaar=2000)
    # Een balkon dat als vertrek is aangeleverd, geeft een soort-mismatch-warning.
    eenheid.ruimten = [
        *(eenheid.ruimten or []),
        ruimte(Ruimtedetailsoort.balkon, naam="Balkon2", soort=Ruimtesoort.vertrek),
    ]

    meldingen = _soort_warnings_per_woningwaardering(
        ZelfstandigeWoonruimten(peildatum=peildatum), eenheid
    )

    assert meldingen == [
        "Ruimte 'Balkon2' (balkon2) is aangeleverd als Vertrek maar wordt "
        "gewaardeerd als Buitenruimte"
    ]


def test_een_nieuwe_woningwaardering_classificeert_de_ruimte_opnieuw(
    peildatum: date,
) -> None:
    """Een tweede woningwaardering van dezelfde eenheid gebruikt de classificatie van de eerste niet."""
    stelsel = ZelfstandigeWoonruimten(peildatum=peildatum)
    eenheid = meergezinswoning_van_71_m2(bouwjaar=2000)
    balkon = ruimte(Ruimtedetailsoort.balkon, naam="Balkon2")
    eenheid.ruimten = [*(eenheid.ruimten or []), balkon]

    eerste = _soort_warnings_per_woningwaardering(stelsel, eenheid)
    # Na de eerste woningwaardering verandert de input: het balkon is nu als vertrek
    # aangeleverd. Alleen een nieuwe classificatie ziet dat.
    balkon.soort = Ruimtesoort.vertrek
    tweede = _soort_warnings_per_woningwaardering(stelsel, eenheid)

    assert eerste == []
    assert tweede == [
        "Ruimte 'Balkon2' (balkon2) is aangeleverd als Vertrek maar wordt "
        "gewaardeerd als Buitenruimte"
    ]
