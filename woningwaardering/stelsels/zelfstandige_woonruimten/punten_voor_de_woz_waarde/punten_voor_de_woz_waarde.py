import warnings
from datetime import date
from decimal import ROUND_DOWN, Decimal
from importlib.resources import files

import pandas as pd
from loguru import logger

from woningwaardering.stelsels import utils
from woningwaardering.stelsels.builders import WaarderingsgroepBuilder
from woningwaardering.stelsels.gedeelde_logica.bijzondere_voorzieningen import (
    waardeer_bijzondere_voorzieningen,
)
from woningwaardering.stelsels.gedeelde_logica.parkeerruimten import (
    TYPE_I,
    parkeertype,
    voldoet_aan_oppervlakte_eis,
)
from woningwaardering.stelsels.gedeelde_logica.punten_voor_de_woz_waarde import (
    meest_recente_relevante_woz_eenheid,
    ontbrekende_relevante_woz_toelichting,
    waardepeildatum_van_woz_eenheid,
)
from woningwaardering.stelsels.stelselgroep import Stelselgroep
from woningwaardering.vera.bvg.generated import (
    EenhedenEenheid,
    EenhedenEenheidadres,
    EenhedenWozEenheid,
    WoningwaarderingResultatenWoningwaarderingCriteriumGroep,
    WoningwaarderingResultatenWoningwaarderingGroep,
    WoningwaarderingResultatenWoningwaarderingResultaat,
)
from woningwaardering.vera.referentiedata import (
    Woningwaarderingstelsel,
    Woningwaarderingstelselgroep,
)
from woningwaardering.vera.referentiedata.meeteenheid import Meeteenheid

LOOKUP_TABEL_FOLDER = (
    "stelsels/zelfstandige_woonruimten/punten_voor_de_woz_waarde/lookup_tabellen"
)

DATUM_FORMAT = "%d-%m-%Y"

# Criterium-id-segment voor rubriek 11.2 (nieuwbouwminimum).
NIEUWBOUW_MINIMUM_PUNTEN_ID = "nieuwbouw_minimum_punten"
# Volledige pad-id voor andere stelselgroepen; niet zelf reconstrueren.
NIEUWBOUW_MINIMUM_PUNTEN_CRITERIUM_ID = f"{Woningwaarderingstelselgroep.punten_voor_de_woz_waarde.name}__{NIEUWBOUW_MINIMUM_PUNTEN_ID}"
# Criterium-id-segment voor rubriek 11.3 (cap op de WOZ).
MAXIMERING_WOZ_PUNTEN_ID = "maximering_woz_punten"
# Volledige pad-id voor andere stelselgroepen; niet zelf reconstrueren.
MAXIMERING_WOZ_PUNTEN_CRITERIUM_ID = f"{Woningwaarderingstelselgroep.punten_voor_de_woz_waarde.name}__{MAXIMERING_WOZ_PUNTEN_ID}"


class PuntenVoorDeWozWaarde(Stelselgroep):
    def __init__(
        self,
        peildatum: date = date.today(),
    ) -> None:
        self.stelsel = Woningwaarderingstelsel.zelfstandige_woonruimten
        self.stelselgroep = Woningwaarderingstelselgroep.punten_voor_de_woz_waarde
        super().__init__(
            peildatum=peildatum,
        )
        self.pd_woz_factor = pd.read_csv(
            str(
                files("woningwaardering").joinpath(
                    f"{LOOKUP_TABEL_FOLDER}/woz_factor.csv"
                )
            ),
            parse_dates=["Peildatum"],
        )
        self.pd_minimum_woz_waarde = pd.read_csv(
            str(
                files("woningwaardering").joinpath(
                    f"{LOOKUP_TABEL_FOLDER}/minimum_woz_waarde.csv"
                )
            ),
            parse_dates=["Peildatum"],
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

        def _niet_waardeerbaar() -> WoningwaarderingResultatenWoningwaarderingGroep:
            # Incomplete invoer: geen waardering. ``punten = None`` (niet 0) zodat dit
            # onderscheidbaar is van een berekende nulscore.
            logger.info(
                f"Eenheid ({eenheid.id}): krijgt geen punten voor {self.stelselgroep.naam}"
            )
            groep = waarderingsgroep_builder.build()
            groep.punten = None
            return groep

        if not woningwaardering_resultaat or not woningwaardering_resultaat.groepen:
            logger.debug(
                f"Eenheid ({eenheid.id}): geen woningwaarderingresultaat gevonden; het woningwaarderingresultaat wordt aangemaakt"
            )
            # Inline: ZelfstandigeWoonruimten importeert deze stelselgroep (circulaire import).
            from woningwaardering.stelsels.zelfstandige_woonruimten.zelfstandige_woonruimten import (  # noqa: PLC0415
                ZelfstandigeWoonruimten,
            )

            woningwaardering_resultaat = ZelfstandigeWoonruimten(
                peildatum=self.peildatum
            ).waardeer(
                eenheid,
                negeer_stelselgroep=Woningwaarderingstelselgroep.punten_voor_de_woz_waarde,
            )

        woz_eenheid = meest_recente_relevante_woz_eenheid(eenheid, self.peildatum)
        gebruikt_minimum_waarde = False

        # Gebruik de minimum WOZ-waarde als er geen relevante WOZ-waarde is
        if woz_eenheid is None:
            warnings.warn(
                f"Eenheid ({eenheid.id}): {ontbrekende_relevante_woz_toelichting(eenheid, self.peildatum)}",
                UserWarning,
            )
            woz_eenheid = self._haal_minimum_woz_waarde_op()
            logger.info(
                f"Eenheid ({eenheid.id}): de minimum WOZ-waarde wordt gebruikt: voor peildatum {self.peildatum} is die €{woz_eenheid.vastgestelde_waarde:.0f} (waardepeildatum: {woz_eenheid.waardepeildatum})"
            )
            gebruikt_minimum_waarde = True
        else:
            # Als er een relevante WOZ-waarde is, gebruik die
            logger.debug(
                f"Eenheid ({eenheid.id}): WOZ-waarde op waardepeildatum {woz_eenheid.waardepeildatum} is €{woz_eenheid.vastgestelde_waarde:.0f}"
            )

        waardepeildatum = pd.to_datetime(waardepeildatum_van_woz_eenheid(woz_eenheid))
        woz_waarde = Decimal(str(woz_eenheid.vastgestelde_waarde))

        # De WOZ-factor wordt bepaald op basis van de waardepeildatum van de WOZ-waarde.
        filtered = self.pd_woz_factor[
            self.pd_woz_factor["Peildatum"] <= waardepeildatum
        ]
        if len(filtered) == 0:
            raise ValueError(
                f"Eenheid ({eenheid.id}): lookuptabel geeft geen resultaat voor peildatum {waardepeildatum} voor {self.stelselgroep.naam}."
            )
        # Neem de meest recente datum die kleiner of gelijk is aan de waardepeildatum
        factoren = filtered.nlargest(1, "Peildatum")

        factor_onderdeel_I = Decimal(str(factoren["Onderdeel I"].values[0]))

        oppervlakte = self.bepaal_oppervlakte(eenheid, woningwaardering_resultaat)

        if oppervlakte == 0:
            warnings.warn(
                f"Eenheid ({eenheid.id}): kan geen punten voor de WOZ waarde berekenen omdat het totaal van de oppervlakte van stelselgroepen {Woningwaarderingstelselgroep.oppervlakte_van_vertrekken.naam} en {Woningwaarderingstelselgroep.oppervlakte_van_overige_ruimten.naam} 0 is",
                UserWarning,
            )
            return _niet_waardeerbaar()

        # Bepaal de juiste factor voor onderdeel II (kan speciale COROP factor zijn)
        factor_onderdeel_II = self._bepaal_factor_onderdeel_II(eenheid, factoren)

        # 2.11.2 Punten voor de WOZ-waarde: "Rond dit puntenaantal niet af." (onderdeel I en II).
        # Het rubriektotaal volgt paragraaf 2.1.4: kwartafronding op de som van I en II.
        punten_onderdeel_I = woz_waarde / factor_onderdeel_I
        punten_onderdeel_II = woz_waarde / oppervlakte / factor_onderdeel_II
        woz_punten_onafgerond = punten_onderdeel_I + punten_onderdeel_II

        logger.info(
            f"Eenheid ({eenheid.id}): Punten voor de WOZ-waarde onderdeel I is "
            f"{woz_waarde:.0f} / {factor_onderdeel_I:.0f} = {punten_onderdeel_I}"
        )
        logger.info(
            f"Eenheid ({eenheid.id}): Punten voor de WOZ-waarde onderdeel II is "
            f"{woz_waarde:.0f} / {oppervlakte:.2f} / {factor_onderdeel_II:.0f} = "
            f"{punten_onderdeel_II}"
        )

        # Toon de WOZ-waarde of minimumwaarde in de resultaten
        if gebruikt_minimum_waarde:
            naam_woz_waarde = (
                "Minimum WOZ-waarde (geen relevante WOZ-waarde beschikbaar)"
            )
        else:
            naam_woz_waarde = f"WOZ-waarde op waardepeildatum {waardepeildatum.strftime(DATUM_FORMAT)}"

        # De WOZ-waarde staat als eerste waardering onder de stelselgroep.
        waarderingsgroep_builder.met_onderliggend(
            id="woz_waarde",
            naam=naam_woz_waarde,
            aantal=int(woz_waarde),
            meeteenheid=Meeteenheid.euro,
        )

        onderdeel_i = waarderingsgroep_builder.met_onderliggend(
            id="onderdeel_I",
            naam="Onderdeel I",
            # 2.11.2 Punten voor de WOZ-waarde: "Rond dit puntenaantal niet af."
            punten=float(punten_onderdeel_I),
        )

        # indien de minimumwaarde wordt gebruikt, toon dit in de resultaten
        if gebruikt_minimum_waarde:
            onderdeel_i.met_onderliggend(
                id="minimum_woz_waarde",
                naam="Minimum WOZ-waarde gebruikt voor berekening",
                aantal=int(woz_waarde),
                meeteenheid=Meeteenheid.euro,
            )
        onderdeel_i.met_onderliggend(
            id="factor_I",
            naam="Factor I",
            aantal=factor_onderdeel_I,
            meeteenheid=Meeteenheid.euro,
        )

        onderdeel_ii = waarderingsgroep_builder.met_onderliggend(
            id="onderdeel_II",
            naam="Onderdeel II",
            # 2.11.2 Punten voor de WOZ-waarde: "Rond dit puntenaantal niet af."
            punten=float(punten_onderdeel_II),
        )

        # indien de minimumwaarde wordt gebruikt, toon dit in de resultaten
        if gebruikt_minimum_waarde:
            onderdeel_ii.met_onderliggend(
                id="minimum_woz_waarde",
                naam="Minimum WOZ-waarde gebruikt voor berekening",
                aantal=int(woz_waarde),
                meeteenheid=Meeteenheid.euro,
            )

        onderdeel_ii.met_onderliggend(
            id="oppervlakte_vertrekken_en_overige_ruimten",
            naam="Oppervlakte van vertrekken en overige ruimten",
            aantal=oppervlakte,
            meeteenheid=Meeteenheid.vierkante_meter_m2,
        )
        onderdeel_ii.met_onderliggend(
            id="factor_II",
            naam="Factor II",
            aantal=factor_onderdeel_II,
            meeteenheid=Meeteenheid.euro,
        )

        self._corrigeer_woz_punten(
            waarderingsgroep_builder,
            eenheid,
            woningwaardering_resultaat,
            woz_punten_onafgerond,
        )

        woningwaardering_groep = waarderingsgroep_builder.build()

        logger.info(
            f"Eenheid ({eenheid.id}): krijgt in totaal {woningwaardering_groep.punten} punten voor {self.stelselgroep.naam}"
        )

        return woningwaardering_groep

    def _corrigeer_woz_punten(
        self,
        waarderingsgroep_builder: WaarderingsgroepBuilder,
        eenheid: EenhedenEenheid,
        woningwaardering_resultaat: WoningwaarderingResultatenWoningwaarderingResultaat,
        woz_punten_onafgerond: Decimal,
    ) -> None:
        """
        Past WOZ-correcties toe: nieuwbouwminimum (§2.11.5) en daarna de 33%-cap (§2.11.7).

        Pipeline:
            1. Onafgeronde onderdelen I + II.
            2. Nieuwbouwminimum (2015-2019, ≥110 punten op rubrieken 1-10/12) wanneer
               WOZ < 40 punten; daarna geen cap (26,6% → geen aftopping).
            3. Anders: 33%-cap wanneer de woningwaardering zonder cap (rubrieken
               1-10, 11.1 en 12; rubrieksom ná 2.1.4, daarna 2.1.5) ≥ 187 punten,
               tenzij COROP of minimum WOZ-waarde van toepassing is.

        Args:
            waarderingsgroep_builder (WaarderingsgroepBuilder): Builder voor deze stelselgroep.
            eenheid (EenhedenEenheid): De eenheid.
            woningwaardering_resultaat (WoningwaarderingResultatenWoningwaarderingResultaat): Woningwaarderingresultaten.
            woz_punten_onafgerond (Decimal): Som van onafgeronde onderdelen I en II.
        """

        woz_punten = woz_punten_onafgerond

        # Het nieuwbouwminimum en de cap rekenen allebei met rubriek 12. Bereken haar
        # één keer, zodat de hulpberekening de eenheid niet twee keer doorloopt.
        punten_rubriek_12 = self._punten_rubriek_12(
            eenheid, woningwaardering_resultaat, woz_punten
        )
        logger.debug(
            f"Eenheid ({eenheid.id}): {Woningwaarderingstelselgroep.bijzondere_voorzieningen.naam} telt mee met {punten_rubriek_12} punten voor het nieuwbouwminimum en de cap op de WOZ"
        )

        minimum_woz_punten = self._bereken_minimum_punten_nieuwbouw(
            eenheid, woningwaardering_resultaat, woz_punten, punten_rubriek_12
        )

        # §2.11.5 [ZEL]: nieuwbouwminimum; na toepassing geen cap (§2.11.7, 26,6%).
        if 0.0 < woz_punten < minimum_woz_punten:
            waarderingsgroep_builder.met_onderliggend(
                id=NIEUWBOUW_MINIMUM_PUNTEN_ID,
                naam=f"Nieuwbouw: min. {minimum_woz_punten} punten",
                punten=float(minimum_woz_punten - woz_punten),
            )
            return

        # 2.1.4 Algemene rekenregel afronding per rubriek: rubriektotalen zijn exact op
        # kwartpunten. De 33%-grondslag gebruikt die som; niet tussentijds op hele punten
        # afronden. De WOZ-rubriek volgt 2.11.2: I+II niet tussentijds afronden, de som
        # op een kwart punt.
        # Wettekst, Bijlage I onder A, onderdeel 11.3: "Het aandeel van de punten voor
        # de WOZ-waarde in de waardering van de woning is niet groter dan 33 procent."
        # De waardering van de woning omvat rubriek 12 (slotopmerking bijlage I: "met
        # inbegrip van de bij zorgwoningen geldende toeslag"); zie de implementatie-
        # toelichting, 2.11.7. Rubriek 12 wordt pas na deze stelselgroep gewaardeerd,
        # dus berekenen we haar hier, met de verhoging over 1 t/m 11.1 (vóór de cap).
        overige_punten = (
            self._punten_rubrieken_1_tot_en_met_10(woningwaardering_resultaat)
            + punten_rubriek_12
        )

        woz_punten_rubriek = utils.rond_af_op_kwart(woz_punten)
        totaal_kwartpunten_zonder_cap = overige_punten + woz_punten_rubriek
        # 11.3 CAP op de WOZ: "Deze beperking geldt niet voor ... woningen waarvan de
        # waardering zonder die beperking lager is dan 187 punten." Die waardering is
        # het puntentotaal van de woning, per 2.1.5 / slotopmerking bijlage I na
        # eindsaldering op hele punten. Niet: alleen de WOZ-rubriek op hele punten.
        waardering_zonder_cap = utils.rond_af(totaal_kwartpunten_zonder_cap, 0)
        correctie_punten = self._cap_punten(eenheid, woz_punten, overige_punten)

        if correctie_punten is not None:
            # De WOZ-rubriek na de cap, zoals de woning haar krijgt: de correctie
            # rekent vanaf de onafgeronde onderdelen I + II, de som op een kwart punt.
            totaal_kwartpunten_met_cap = overige_punten + utils.rond_af_op_kwart(
                woz_punten + correctie_punten
            )
            waardering_met_cap = utils.rond_af(totaal_kwartpunten_met_cap, 0)

            logger.debug(
                f"Eenheid ({eenheid.id}): waardering zonder cap: {waardering_zonder_cap} "
                f"punten. Na toepassing van cap: {waardering_met_cap} punten"
            )

            # 11.3: "Wanneer een woning zonder die beperking een waardering heeft van
            # meer dan 186 punten en door deze beperking een waardering krijgt die
            # lager is dan 187 punten, geldt een waardering van 186 punten voor de
            # woning."
            if waardering_zonder_cap > 186 and waardering_met_cap < 187:
                logger.info(
                    f"Eenheid ({eenheid.id}): wordt gewaardeerd met 186 punten totaal door de cap op de WOZ voor {self.stelselgroep.naam}"
                )
                correctie_punten = Decimal("186") - totaal_kwartpunten_zonder_cap
                waarderingsgroep_builder.met_onderliggend(
                    id=MAXIMERING_WOZ_PUNTEN_ID,
                    naam="Maximering WOZ-punten tot 186 punten totaal",
                    punten=float(correctie_punten),
                )
            else:
                logger.info(
                    f"Eenheid ({eenheid.id}): wordt gewaardeerd met maximaal 33% van het totale puntenaantal van de eenheid door de cap op de WOZ voor {self.stelselgroep.naam}"
                )
                waarderingsgroep_builder.met_onderliggend(
                    id=MAXIMERING_WOZ_PUNTEN_ID,
                    naam="Maximering WOZ-punten tot 33% van totaal",
                    punten=float(correctie_punten),
                )

    def _cap_punten(
        self,
        eenheid: EenhedenEenheid,
        woz_punten: Decimal,
        overige_punten: Decimal,
    ) -> Decimal | None:
        """
        Berekent de cap op de WOZ. Maximaal 33% van het
        totale puntenaantal van een woning mag bepaald worden door de WOZ-waarde
        van de woning.

        Uitzonderingen:
        - Woningen met minder dan 187 punten totaal
        - Kleine nieuwbouwwoningen (<40m²) in COROP-regio's Amsterdam en Utrecht (2018-2022)

        Args:
            eenheid (EenhedenEenheid): De eenheid.
            woz_punten (Decimal): Het aantal punten voor de stelselgroep WOZ-waarde.
            overige_punten (Decimal): Het totaal aantal punten van de rubrieken 1 tot en met 10 en 12.

        Returns:
            Decimal | None: De correctiepunten voor de stelselgroep WOZ-waarde.
        """
        drempel_cap_woz = Decimal("187")
        waardering_zonder_cap = utils.rond_af(
            overige_punten + utils.rond_af_op_kwart(woz_punten), 0
        )

        if waardering_zonder_cap < drempel_cap_woz:
            logger.debug(
                f"Eenheid ({eenheid.id}): cap op de WOZ wordt niet toegepast omdat het totaal aantal punten minder is dan {drempel_cap_woz}"
            )
            return None

        if self._is_corop_regel_van_toepassing(eenheid):
            logger.info(
                f"Eenheid ({eenheid.id}): cap op de WOZ wordt niet toegepast vanwege COROP-uitzondering voor kleine nieuwbouwwoningen in Amsterdam/Utrecht (2018-2022)"
            )
            return None

        # Bereken het maximum aantal WOZ-punten dat toegestaan is
        max_woz_percentage = Decimal("33")
        overige_percentage = Decimal("100") - max_woz_percentage
        max_woz_punten = overige_punten * max_woz_percentage / overige_percentage

        # Pas de cap toe op de WOZ-punten
        capped_woz_punten = min(
            Decimal(str(woz_punten)),
            max_woz_punten,
        )

        # Als de capped WOZ-punten gelijk zijn aan of groter zijn dan de oorspronkelijke
        # WOZ-punten, pas dan geen cap toe
        if capped_woz_punten >= Decimal(str(woz_punten)):
            return None

        # Indien het puntenaandeel voor de WOZ-waarde wordt beperkt op
        # ten hoogste 33%, wordt het aantal punten voor de WOZ-waarde afgerond naar
        # beneden op hele punten.
        correctiepunten = capped_woz_punten - Decimal(str(woz_punten))
        logger.debug(f"Eenheid ({eenheid.id}): cap punten: {correctiepunten}")
        afrondingscorrectie = min(
            (
                utils.rond_af(capped_woz_punten, 0, rounding=ROUND_DOWN)
                - capped_woz_punten
            ),
            Decimal(0.0),
        )
        logger.debug(f"Eenheid ({eenheid.id}): afronding punten: {afrondingscorrectie}")

        return correctiepunten + afrondingscorrectie

    def _haal_minimum_woz_waarde_op(self) -> EenhedenWozEenheid:
        """
        Haalt de minimum WOZ-waarde op op basis van de peildatum waarop de
        woningwaardering wordt berekend en retourneert deze als EenhedenWozEenheid.

        Returns:
            EenhedenWozEenheid: Een EenhedenWozEenheid met de minimum WOZ-waarde
                en de waardepeildatum (1 januari van het jaar voor de datum van de
                opgehaalde minimumwaarde)

        Raises:
            ValueError: Als er iets onverwachts fout gaat bij het gebruiken van een lookup-tabel.
        """
        # De minimum WOZ-waarde wordt bepaald op basis van de peildatum waarop de
        # woningwaardering wordt berekend (self.peildatum), niet de waardepeildatum van
        # de WOZ-waarde.
        peildatum = pd.to_datetime(self.peildatum)
        filtered_df = self.pd_minimum_woz_waarde[
            self.pd_minimum_woz_waarde["Peildatum"] <= peildatum
        ]
        if len(filtered_df) == 0:
            raise ValueError(
                f"Lookuptabel geeft geen resultaat voor peildatum {self.peildatum} voor {self.stelselgroep.naam}."
            )
        # Neem de hoogste datum die kleiner of gelijk is aan de peildatum
        filtered_df = filtered_df.sort_values("Peildatum", ascending=False).head(1)
        minimum_woz_waarde = Decimal(str(filtered_df["Minimumwaarde"].values[0]))
        minimum_woz_waarde_datum = pd.Timestamp(filtered_df["Peildatum"].item()).date()

        # Bij gebruik van de minimumwaarde moet de waardepeildatum 1 januari zijn van
        # het jaar voor de datum van de opgehaalde minimum WOZ-waarde
        waardepeildatum = date(minimum_woz_waarde_datum.year - 1, 1, 1)

        return EenhedenWozEenheid(
            vastgestelde_waarde=float(minimum_woz_waarde),
            waardepeildatum=waardepeildatum,
        )

    def bepaal_oppervlakte(
        self,
        eenheid: EenhedenEenheid,
        woningwaardering_resultaat: WoningwaarderingResultatenWoningwaarderingResultaat,
    ) -> Decimal:
        """
        Geeft de totale oppervlakte van de stelselgroepen oppervlakte van vertrekken, oppervlakte van overige ruimten
        en de som van de oppervlakte van parkeerplekken Type I uit Rubriek 10 / het aantal adressen waar iedere parkeerplek Type I mee gedeeld wordt.

        Args:
            eenheid (EenhedenEenheid): De eenheid.
            woningwaardering_resultaat (WoningwaarderingResultatenWoningwaarderingResultaat): woningwaardering resultaten object.

        Returns:
            Decimal: De totale oppervlakte (rubriek 1 + 2 + parkeerplekken type I uit rubriek 10),
                afgerond op hele m² (0,5 m² of meer naar boven), conform beleid onderdeel II.
        """
        oppervlakte_stelsel_groepen = [
            groep
            for groep in (woningwaardering_resultaat.groepen or [])
            if (
                groep.criterium_groep is not None
                and groep.criterium_groep.stelselgroep
                in (
                    Woningwaarderingstelselgroep.oppervlakte_van_vertrekken,
                    Woningwaarderingstelselgroep.oppervlakte_van_overige_ruimten,
                )
            )
        ]

        oppervlakte = sum(
            (
                utils.som_effectieve_aantal_waarderingen(groep.woningwaarderingen)
                for groep in oppervlakte_stelsel_groepen
            ),
            start=Decimal("0"),
        )
        logger.debug(
            f"Eenheid ({eenheid.id}): oppervlakte van de stelselgroepen {Woningwaarderingstelselgroep.oppervlakte_van_vertrekken.naam} plus {Woningwaarderingstelselgroep.oppervlakte_van_overige_ruimten.naam} is {oppervlakte}m²"
        )

        # Wettekst, Bijlage I onder A, onderdeel 11.1:
        # "die waarde, gedeeld door het aantal m2 van de vertrekken, de overige
        # ruimten en parkeerplekken, bedoeld in de rubrieken 1,2 en10 voor zover
        # het parkeerplek type I betreft"
        # Een plek telt mee als zij in rubriek 10 als type I punten krijgt, met
        # dezelfde deler als daar. Zij telt met haar werkelijke oppervlakte, niet
        # met de standaardmaat van 12 m² (zie de note onder 2.11.2).
        parkeerplekken_oppervlakte = sum(
            (
                Decimal(str(ruimte.oppervlakte))
                * Decimal(str(ruimte.aantal or 1))
                / utils.deler(ruimte)
                for ruimte in (eenheid.ruimten or [])
                if parkeertype(ruimte) == TYPE_I and voldoet_aan_oppervlakte_eis(ruimte)
            ),
            start=Decimal("0"),
        )
        if parkeerplekken_oppervlakte > 0:
            logger.debug(
                f"Eenheid ({eenheid.id}): oppervlakte van de parkeerplekken type I van {Woningwaarderingstelselgroep.gemeenschappelijke_parkeerruimten.naam} is {parkeerplekken_oppervlakte}m²"
            )

        totaal = oppervlakte + parkeerplekken_oppervlakte
        return utils.rond_af(totaal, decimalen=0)

    def _bereken_minimum_punten_nieuwbouw(
        self,
        eenheid: EenhedenEenheid,
        woningwaardering_resultaat: WoningwaarderingResultatenWoningwaarderingResultaat,
        woz_punten_onafgerond: Decimal,
        punten_rubriek_12: Decimal | None = None,
    ) -> Decimal:
        """
        Berekent de minimum punten voor steselgroep WOZ-waarde bij nieuwbouw of hoogniveau renovatie.

        Args:
            eenheid (EenhedenEenheid): De eenheid.
            woningwaardering_resultaat (WoningwaarderingResultatenWoningwaarderingResultaat): woningwaardering resultaten.
            woz_punten_onafgerond (Decimal): Som van onafgeronde onderdelen I en II (rubriek 11.1).
            punten_rubriek_12 (Decimal | None): De punten van rubriek 12, als de aanroeper
                die al heeft berekend. Bij None berekent de functie ze zelf.

        Returns:
            Decimal: De minimum punten voor stelselgroep WOZ-waarde.
        """

        minimum_punten = Decimal("0")
        if not eenheid.bouwjaar:
            warnings.warn(
                f"Eenheid ({eenheid.id}): geen bouwjaar gevonden. Kan niet bepalen of woning onder nieuwbouw valt",
                UserWarning,
            )
            logger.info(
                f"Eenheid ({eenheid.id}): de minimumpunten voor nieuwbouw worden niet toegepast"
            )

        bouwjaar = eenheid.bouwjaar

        # Indien de bouwkundige oplevering of hoogniveau renovatie van de woning heeft
        # plaatsgevonden in de jaren 2015-2019 en die woning voor de onderdelen
        # 1 t/m 10 en 12 van het woningwaarderingsstelsel minimaal 110 punten heeft
        # behaald dan worden, voor het aantal punten voor de WOZ-waarde,
        # minimaal 40 punten toegekend.
        if bouwjaar and 2015 <= bouwjaar <= 2019:
            punten_rubrieken_1_tot_en_met_10 = self._punten_rubrieken_1_tot_en_met_10(
                woningwaardering_resultaat
            )
            if punten_rubriek_12 is None:
                punten_rubriek_12 = self._punten_rubriek_12(
                    eenheid, woningwaardering_resultaat, woz_punten_onafgerond
                )
            punten_critische_stelselgroepen = (
                punten_rubrieken_1_tot_en_met_10 + punten_rubriek_12
            )
            logger.debug(
                f"Eenheid ({eenheid.id}): nieuwbouw of hoogniveau renovatie in de jaren 2015-2019. Punten voor de stelselgroepen 1 t/m 10 en 12: {punten_critische_stelselgroepen}"
            )
            if punten_critische_stelselgroepen >= 110:
                minimum_punten = Decimal("40")
                logger.info(
                    f"Eenheid ({eenheid.id}): nieuwbouw of hoogniveau renovatie in de jaren 2015-2019 en >= 110 punten voor de stelselgroepen 1 t/m 10 en 12. Minimaal 40 punten voor {self.stelselgroep.naam}"
                )

        return minimum_punten

    @staticmethod
    def _groepen_rubrieken_1_tot_en_met_10(
        woningwaardering_resultaat: WoningwaarderingResultatenWoningwaarderingResultaat,
    ) -> list[WoningwaarderingResultatenWoningwaarderingGroep]:
        """Geeft de groepen van de rubrieken 1 tot en met 10 uit het resultaat."""
        return [
            groep
            for groep in woningwaardering_resultaat.groepen or []
            if groep.criterium_groep
            and groep.criterium_groep.stelselgroep
            in (
                Woningwaarderingstelselgroep.oppervlakte_van_vertrekken,  # 1
                Woningwaarderingstelselgroep.oppervlakte_van_overige_ruimten,  # 2
                Woningwaarderingstelselgroep.verkoeling_en_verwarming,  # 3
                Woningwaarderingstelselgroep.energieprestatie,  # 4
                Woningwaarderingstelselgroep.keuken,  # 5
                Woningwaarderingstelselgroep.sanitair,  # 6
                Woningwaarderingstelselgroep.woonvoorzieningen_voor_gehandicapten,  # 7
                Woningwaarderingstelselgroep.buitenruimten,  # 8
                Woningwaarderingstelselgroep.gemeenschappelijke_vertrekken_overige_ruimten_en_voorzieningen,  # 9
                Woningwaarderingstelselgroep.gemeenschappelijke_parkeerruimten,  # 10
            )
        ]

    @classmethod
    def _punten_rubrieken_1_tot_en_met_10(
        cls,
        woningwaardering_resultaat: WoningwaarderingResultatenWoningwaarderingResultaat,
    ) -> Decimal:
        """Geeft de som van de punten van de rubrieken 1 tot en met 10 uit het resultaat."""
        return sum(
            (
                Decimal(str(groep.punten))
                for groep in cls._groepen_rubrieken_1_tot_en_met_10(
                    woningwaardering_resultaat
                )
                if groep.punten
            ),
            Decimal("0"),
        )

    def _punten_rubriek_12(
        self,
        eenheid: EenhedenEenheid,
        woningwaardering_resultaat: WoningwaarderingResultatenWoningwaarderingResultaat,
        woz_punten_onafgerond: Decimal,
    ) -> Decimal:
        """Berekent de punten van rubriek 12 voor het nieuwbouwminimum en de cap op de WOZ.

        Rubriek 12 wordt in het stelsel pas na deze stelselgroep gewaardeerd, dus
        berekenen we haar hier met dezelfde logica als de stelselgroep Bijzondere
        voorzieningen. De 35%-verhoging rekent over de rubrieken 1 tot en met
        11.1: de rubrieken 1 tot en met 10 plus de WOZ-punten vóór minimum en cap.

        Args:
            eenheid (EenhedenEenheid): De eenheid.
            woningwaardering_resultaat (WoningwaarderingResultatenWoningwaarderingResultaat): woningwaardering resultaten.
            woz_punten_onafgerond (Decimal): Som van onafgeronde onderdelen I en II (rubriek 11.1).

        Returns:
            Decimal: De punten van rubriek 12, afgerond op een kwart punt.
        """
        # Wettekst, Bijlage I onder A, onderdeel 11.2: "het totaal aantal punten na
        # saldering van de punten van de onderdelen 1 tot en met 10 en 12, 110 of
        # meer". Onderdeel 12: "Uitsluitend bij zorgwoningen bij: 35% van de
        # ingevolge de onderdelen 1 tot en met 11.1 toegekende punten."
        woz_groep_11_1 = WoningwaarderingResultatenWoningwaarderingGroep(
            criteriumGroep=WoningwaarderingResultatenWoningwaarderingCriteriumGroep(
                stelsel=self.stelsel,
                stelselgroep=self.stelselgroep,
            ),
            punten=float(utils.rond_af_op_kwart(woz_punten_onafgerond)),
        )
        resultaat_tot_en_met_11_1 = WoningwaarderingResultatenWoningwaarderingResultaat(
            stelsel=woningwaardering_resultaat.stelsel,
            groepen=[
                *self._groepen_rubrieken_1_tot_en_met_10(woningwaardering_resultaat),
                woz_groep_11_1,
            ],
        )
        builder = WaarderingsgroepBuilder(
            self.stelsel, Woningwaarderingstelselgroep.bijzondere_voorzieningen
        )
        waardeer_bijzondere_voorzieningen(
            peildatum=self.peildatum,
            eenheid=eenheid,
            stelselgroepen_zonder_opslag=[],
            stelsel=self.stelsel,
            waarderingsgroep_builder=builder,
            woningwaardering_resultaat=resultaat_tot_en_met_11_1,
            # De stelselgroep Bijzondere voorzieningen logt rubriek 12 zelf.
            log=False,
        )
        return Decimal(str(builder.build().punten or 0))

    def _bepaal_factor_onderdeel_II(
        self,
        eenheid: EenhedenEenheid,
        factoren: pd.DataFrame,
    ) -> Decimal:
        """
        Bepaalt de juiste factor voor onderdeel II, rekening houdend met speciale regels
        voor kleine nieuwbouwwoningen (<40m²) in COROP-gebieden Amsterdam en Utrecht (2018-2022).

        Args:
            eenheid (EenhedenEenheid): De eenheid.
            factoren (pd.DataFrame): De factoren uit de lookup tabel.

        Returns:
            Decimal: De factor voor onderdeel II.
        """
        # Standaard factor
        factor_onderdeel_II = Decimal(str(factoren["Onderdeel II"].values[0]))

        # Check of speciale COROP-regels van toepassing zijn
        if self._is_corop_regel_van_toepassing(eenheid):
            factor_onderdeel_II_corop = Decimal(
                str(factoren["Onderdeel II Nieuwbouw/COROP"].values[0])
            )
            logger.info(
                f"Eenheid ({eenheid.id}): speciale COROP-regels van toepassing. Factor onderdeel II is {factor_onderdeel_II_corop} in plaats van {factor_onderdeel_II}"
            )
            return factor_onderdeel_II_corop

        return factor_onderdeel_II

    def _is_corop_regel_van_toepassing(
        self,
        eenheid: EenhedenEenheid,
    ) -> bool:
        """
        Controleert of de speciale COROP-regels van toepassing zijn voor kleine nieuwbouwwoningen
        (<40m²) gelegen in COROP-gebieden Amsterdam en Utrecht (2018-2022).

        Args:
            eenheid (EenhedenEenheid): De eenheid.

        Returns:
            bool: True als de COROP-regels van toepassing zijn, anders False.
        """
        # Check bouwjaar: moet tussen 2018-2022 zijn
        if not eenheid.bouwjaar or not (2018 <= eenheid.bouwjaar <= 2022):
            return False

        if eenheid.gebruiksoppervlakte and eenheid.gebruiksoppervlakte >= 40:
            return False

        # Check COROP-gebied: moet Amsterdam (23) of Utrecht (17) zijn
        if not eenheid.adres:
            warnings.warn(
                f"Eenheid ({eenheid.id}): geen adres gevonden voor COROP-gebied bepaling",
                UserWarning,
            )
            return False

        adres = eenheid.adres

        if not isinstance(adres, EenhedenEenheidadres):
            warnings.warn(
                f"Eenheid ({eenheid.id}): adres is niet van het juiste type voor COROP-gebied bepaling",
                UserWarning,
            )
            return False

        woonplaats = utils.get_woonplaats(adres)

        if woonplaats is None or woonplaats.code is None:
            warnings.warn(
                f"Eenheid ({eenheid.id}): geen woonplaats gevonden voor COROP-gebied bepaling",
                UserWarning,
            )
            return False

        corop_gebied = utils.get_corop_voor_woonplaats(woonplaats.code)

        if corop_gebied is None:
            warnings.warn(
                f"Eenheid ({eenheid.id}): geen COROP-gebied gevonden voor woonplaats {woonplaats.code}",
                UserWarning,
            )
            return False

        # COROP codes: Amsterdam = "23" (Groot-Amsterdam), Utrecht = "17" (Utrecht)
        if corop_gebied["code"] not in ["23", "17"]:
            return False

        if eenheid.gebruiksoppervlakte is None:
            warnings.warn(
                f"Eenheid ({eenheid.id}): geen gebruiksoppervlakte gevonden voor eenheid in COROP-gebied Amsterdam/Utrecht",
                UserWarning,
            )
            return False

        logger.debug(
            f"Eenheid ({eenheid.id}): COROP-regels van toepassing - Bouwjaar: {eenheid.bouwjaar}, Gebruiksoppervlakte: {eenheid.gebruiksoppervlakte}m², COROP-gebied: {corop_gebied['naam']} ({corop_gebied['code']})"
        )

        return True
