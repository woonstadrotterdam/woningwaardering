# test_vliering_met_trap_wordt_als_overige_ruimte_gewaardeerd

Een vliering met een trap wordt zonder aftrek als overige ruimte gewaardeerd.

Bron:
- implementatietoelichting zelfstandige woonruimten, 2.2.2.3
- wettekst, Bijlage I onder A, toelichting rubriek 2

## Rapport

```text
OPPERVLAKTE VAN OVERIGE RUIMTEN
  Vliering                                                           10.00 m²
                                                                    ------      ------
  Totaal                                                             10.00 m²     7.50 pt
```

## Waarschuwingen

Geen.

## Input

```json
{
  "ruimten": [
    {
      "id": "vliering",
      "soort": {
        "code": "OVR",
        "naam": "Overige ruimten"
      },
      "detailSoort": {
        "code": "VLI",
        "naam": "Vliering"
      },
      "naam": "Vliering",
      "oppervlakte": 10.0,
      "bouwkundigeElementen": [
        {
          "id": "trap",
          "naam": "Trap",
          "soort": {
            "code": "VOO",
            "naam": "Voorziening"
          },
          "detailSoort": {
            "code": "TRA",
            "naam": "Trap"
          }
        }
      ]
    }
  ]
}
```

## Output

```json
{
  "criteriumGroep": {
    "stelsel": {
      "code": "ZEL",
      "naam": "Zelfstandige woonruimten"
    },
    "stelselgroep": {
      "code": "OOZ",
      "naam": "Oppervlakte van overige ruimten"
    }
  },
  "punten": 7.5,
  "woningwaarderingen": [
    {
      "aantal": 10.0,
      "criterium": {
        "id": "oppervlakte_van_overige_ruimten__vliering",
        "naam": "Vliering",
        "meeteenheid": {
          "code": "M2",
          "naam": "Vierkante meter, m2"
        }
      }
    }
  ]
}
```
