# Logging en waarschuwingen

De package geeft op drie manieren een melding: met de logger van `loguru`, met `warnings.warn()` en met `raise`.
Logging staat standaard uit.
In [Aan de slag](../aan-de-slag/index.md#warnings) staat hoe een gebruiker logging en warnings aanzet.

## Welk signaal kies je

| Situatie                                                                                                                                       | Signaal                                    |
| ---------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------ |
| De package kan voor de eenheid niets berekenen. Een voorbeeld: het stelsel ontbreekt, of de peildatum valt buiten de ondersteunde periode.      | `raise`                                    |
| Er is een toestand die niet kan voorkomen als de code en de lookuptabellen kloppen. Een voorbeeld: een lookup geeft geen resultaat.            | `raise`                                    |
| Input ontbreekt of is ongeldig. Daardoor slaat de package een onderdeel over of gebruikt hij een standaardwaarde.                              | `warnings.warn(..., UserWarning)`          |
| Input heeft een verouderde vorm.                                                                                                               | `warnings.warn(..., DeprecationWarning)`   |
| Het totaal van een stelselgroep, de punten, opslag of aftrek van een criterium, of een keuze in de berekening die de punten verandert.         | `logger.info`                              |
| Een tussenwaarde, een stap in de berekening of een criterium dat niet van toepassing is.                                                       | `logger.debug`                             |
| Een probleem in de omgeving, waar de package omheen werkt. Een voorbeeld: de locale ontbreekt.                                                 | `logger.warning`                           |
| Een exceptie die niemand afvangt. Alleen de exception hook in `_setup.py` gebruikt dit level.                                                  | `logger.error`                             |

Meld een inputprobleem één keer met `warnings.warn()`.
Meld daarna het gevolg voor de punten met `logger.info`.
Een voorbeeld: ONZ meldt "geen WOZ-waarde" als warning en "Laagste puntenaantal wordt toegepast" als INFO.
Geeft de code verderop al een INFO-melding met het gevolg, dan is een tweede melding niet nodig.
Een voorbeeld: zonder bruikbaar energielabel meldt de berekening op bouwjaar het gevolg.

Soms is een criterium niet van toepassing omdat de voorwaarde ontbreekt, zoals bij "Eenheid (…) is geen zorgwoning".
Gebruik dan `logger.debug`.
Als een andere beleidsregel het criterium uitsluit, is dat een keuze in de berekening.
Gebruik dan `logger.info`.

Telt een ruimte niet mee voor een stelselgroep omdat de voorwaarde ontbreekt? Gebruik dan `meld_niet_meetellende_ruimte` uit `woningwaardering/stelsels/utils.py`.
Tijdens een woningwaardering geeft `Stelsel` per stelselgroep één melding met alle ruimten die niet meetellen.

Ontbreekt een veld van een ruimte, zoals de soort, de detailsoort of de oppervlakte? Gebruik dan `meld_ontbrekend_veld` uit `woningwaardering/stelsels/utils.py`.
Tijdens een woningwaardering geeft de functie de warning één keer per ruimte en veld, ook als meer stelselgroepen het veld controleren.
De INFO-logregel komt per stelselgroep en noemt ook de oorzaak, want de warning staat misschien bij een andere stelselgroep.
Een voorbeeld: `Ruimte 'Keuken' (…) telt niet mee voor Keuken, want de detailsoort ontbreekt`.

## Tekst van een melding

- Schrijf de melding in het Nederlands, met de termen uit `GLOSSARY.md` in de root van de repository. Tekst uit een externe library blijft zoals hij is.
- Gaat de melding over één eenheid of één ruimte? Begin de melding dan met `Eenheid ({eenheid.id})` of `Ruimte '{ruimte.naam}' ({ruimte.id})`.
- Begint de tekst na het voorvoegsel met een vervoegd werkwoord, zoals "krijgt", "is" of "heeft"? Dan is de melding een zin: schrijf geen dubbele punt na het voorvoegsel. Een voorbeeld: `Eenheid (…) krijgt in totaal 8.0 punten voor Sanitair`.
- Begint de tekst anders, bijvoorbeeld met "geen", een getal of een zelfstandig naamwoord? Schrijf dan een dubbele punt na het voorvoegsel. Een voorbeeld: `Eenheid (…): geen WOZ-waarde aangeleverd`.
- Begin de tekst na het voorvoegsel met een kleine letter, behalve bij een naam, zoals de naam van een stelselgroep.
- Eindig de melding zonder punt.
- Schrijf een oppervlakte als `m²`, niet als `m2`.
- Meld het totaal van een stelselgroep als "krijgt in totaal N punten voor <stelselgroep>".

## Eén melding per eenheid

Gedeelde code geeft een melding niet meer dan één keer per eenheid.
Roept een tweede stelselgroep dezelfde berekening aan? Gebruik dan het resultaat opnieuw, en bereken het niet nog een keer.
Berekent een stelselgroep een andere stelselgroep vooraf, zoals de WOZ met rubriek 12? Zet de logregels van die hulpberekening dan uit.
De test `test_woningwaardering_geeft_elke_logregel_een_keer_per_eenheid` in `tests/test_woningwaardering.py` bewaakt dit voor alle testmodellen.

## Warnings

In stelselgroepen genereren we gebruikerswaarschuwingen met `warnings.warn()`, bijvoorbeeld:

```python
warnings.warn("Dit is een warning", UserWarning)
```

Het filter in `woningwaardering/_setup.py` maakt alleen een error van een `UserWarning` van een module van woningwaardering. Met een `stacklevel` hoort de warning bij de module van de aanroeper. Geef een `stacklevel` daarom alleen mee als elke aanroeper in woningwaardering zit, zoals bij `meld_ontbrekend_veld`. Anders wordt de warning geen error.

Het gebruikersgedrag (`UserWarning` → standaard error, `simplefilter`, `DeprecationWarning`) staat in [Aan de slag](../aan-de-slag/index.md#warnings).

Toont de warningfilter een warning, dan logt de package hem met `logger.warning()` als logging aanstaat. Python toont hem dan ook op de standaardfoutuitvoer (_stderr_), ook als logging uitstaat.
Bij de filter `error`, de standaard, geeft de warning een exceptie. Bij de filter `ignore` komt de warning niet in de log, en blijft alleen de INFO-logregel met het gevolg.
Wil je doorrekenen en de warnings in de log zien? Gebruik dan de filter `default`.

### Warning vs Exception

In de stelselgroepen gebruiken we doorgaans `warnings.warn()` in plaats van het raisen van een exceptie.
Daardoor kunnen stelselgroepen waarvoor de data wel compleet genoeg is nog steeds worden berekend, mits `warnings.simplefilter` op `default` staat.
