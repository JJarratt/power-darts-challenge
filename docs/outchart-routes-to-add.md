# Outchart routes to add

Routes reviewed from the posted 61–170 outchart. Notation: `S16` is a single 16, `25` is the outer bull, and `BULL` is the inner bull (50). In the original chart, a finishing `D25` is treated as `BULL`.

## Added to `app/outchart.json`

The following 77 direct alternatives were missing and have now been added. Defaults were left unchanged; new routes were appended to each score's alternative list. A further 9 routes from the Darts501 PDF (below) bring the total added to 86 and the chart total to 174 alternatives.

- **150:** T20-BULL-D20
- **148:** T20-T16-D20
- **145:** T20-T19-D14
- **144:** T18-T18-D18<br>T20-T16-D18
- **142:** T20-T18-D14<br>T20-BULL-D16
- **141:** T17-T18-D18
- **140:** T20-T20-D10
- **139:** T19-T18-D14<br>T19-BULL-D16
- **135:** BULL-T19-D14<br>T20-T17-D12
- **134:** T20-T14-D16
- **132:** T20-T20-D6<br>T20-T12-D18
- **131:** T20-T13-D16<br>T19-T14-D16
- **129:** T19-T20-D6
- **128:** T18-T14-D16<br>T18-T18-D10
- **125:** T18-T13-D16
- **117:** T20-S17-D20
- **116:** T20-S16-D20
- **115:** T19-S18-D20
- **114:** T20-S14-D20<br>T18-S20-D20
- **113:** T20-S13-D20
- **112:** T18-S18-D20<br>T19-S19-D18
- **111:** T20-S19-D16<br>T17-S20-D20
- **110:** T20-S18-D16
- **109:** T20-S17-D16<br>T19-S20-D16
- **108:** T19-S19-D16<br>T18-S18-D18<br>T20-S16-D16<br>T17-S17-D20
- **107:** T20-S15-D16<br>T19-S18-D16
- **106:** T20-S6-D20<br>T20-S10-D18
- **104:** T20-S12-D16<br>T18-S18-D16<br>T19-S15-D16
- **103:** T20-S11-D16
- **102:** T20-S6-D18<br>S20-BULL-D16
- **101:** T19-S12-D16<br>S19-BULL-D16
- **100:** S20-T16-D16 — source note: not recommended under pressure
- **99:** T19-S6-D18
- **95:** BULL-S13-D16
- **94:** BULL-S12-D16
- **93:** BULL-S11-D16
- **92:** BULL-S10-D16
- **91:** BULL-S9-D16
- **85:** T19-D14<br>BULL-S3-D16
- **84:** T16-D18<br>BULL-D17
- **83:** BULL-S1-D16
- **81:** BULL-S15-D8
- **74:** T18-D10
- **72:** T12-D18
- **71:** T17-D10
- **69:** T15-D12
- **68:** T12-D16
- **66:** T14-D12<br>T18-D6<br>BULL-D8
- **65:** T11-D16<br>T19-D4
- **63:** T17-D6
- **62:** T14-D10
- **61:** T15-D8

## Additional routes from the Darts501 PDF

Source: https://darts501.com/download/darts501-checkout-chart.pdf (one route per score, 60–170; bogeys omitted).

The following 9 PDF routes were missing and have been added as alternatives (defaults unchanged):

- **137:** T19-T16-D16
- **124:** T20-T16-D8
- **122:** T18-T20-D4
- **121:** T17-T10-D20
- **119:** T19-T10-D16
- **105:** T19-S16-D16
- **103:** T20-S3-D20
- **101:** T20-S1-D20
- **88:** T16-D20 — note: the first posted chart flags this as “avoid this”, while the Darts501 PDF lists it as its 88 route; it is included here only as an alternative, with the default left as T20-D14.

## Already present (not duplicated)

- **106:** T20-S14-D16
- **102:** T20-S10-D16

## Not added in this pass

- **Parenthetical miss-contingencies:** the posted chart includes many “if the first dart lands single/outer instead of treble/bull, then …” sequences (for example 130: S20-T20-BULL; 129: S19-T20-BULL; 117: S20-T19-D20; 100: S20-T20-D10). The app currently cycles planned routes only, not dart-outcome branches, so these were left for a possible future expert mode.
- **“Avoid this” routes:** not added where the source explicitly advises against them (for example 130: T20-T18-D8 / T20-T10-D20; 118: T18-S14-BULL; 88: T16-D20; 77: T15-D16). Note that the app already contains T16-D16 on 80 and T13-D20 on 79 even though the posted chart flags those as avoid-this options.
