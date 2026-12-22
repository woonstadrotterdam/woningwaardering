# test_vliering_zonder_trap_wordt_niet_gewaardeerd

Een vliering zonder trap en zonder vlizotrap wordt niet gewaardeerd.

Bron:
- implementatietoelichting zelfstandige woonruimten, 2.2.2.3
- wettekst, Bijlage I onder A, toelichting rubriek 2

## Rapport

Geen waarderingen voor Oppervlakte van overige ruimten.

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
      "oppervlakte": 10.0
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
  "punten": 0.0,
  "woningwaarderingen": []
}
```
