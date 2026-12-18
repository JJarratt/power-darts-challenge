# Outchart routes to add

Routes reviewed from the posted 61–170 outchart. Notation: `S16` is a single 16, `25` is the outer bull, and `BULL` is the inner bull (50). In the original chart, a finishing `D25` is treated as `BULL`.

**Status:** all sourced routes below from the posted chart, Darts501 PDF, 99darts, iforwms, and Darts Checkout Assistant have now been added to `app/outchart.json` (286 alternatives after removing the 19 single-single-double and 43 single-treble-double alternatives listed in the source sections). The exhaustive math-audit combinations at the end are intentionally not added.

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

## Additional routes from 99darts.com

Source: https://99darts.com/checkout-table/ — crawled for this review. The site lists the main route per dart count plus expanded alternatives. The routes below were **not present** in `app/outchart.json` at crawl time and are recorded here for review; they have not been added to the chart yet. `DB` is shown as `BULL` and `SB` as `25` to match app tokens.

- **161:** T19-T18-BULL
- **158:** T18-T18-BULL
- **154:** T20-T20-D17
- **150:** T20-T20-D15
- **148:** T18-T18-D20
- **142:** T19-T15-D20; T17-T17-D20
- **141:** T20-T15-D18; T19-T16-D18
- **140:** T20-D20-D20; T18-T18-D16
- **138:** T19-T15-D18
- **137:** T20-T15-D16
- **136:** T20-T16-D14; T20-D18-D20
- **135:** 25-T20-BULL
- **134:** T17-T17-D16
- **133:** T20-T15-D14
- **132:** 25-T19-BULL
- **131:** T17-D20-D20
- **130:** S20-T20-BULL; T19-T19-D8
- **129:** S19-T20-BULL; T19-T12-D18; T20-T19-D6
- **128:** S18-T20-BULL
- **127:** S20-T19-BULL; T20-S17-BULL
- **126:** S19-T19-BULL
- **125:** BULL-25-BULL; T15-D20-D20
- **124:** S20-T18-BULL; T20-D16-D16
- **123:** S19-T18-BULL; T19-S16-BULL
- **122:** T18-S18-BULL; 25-T19-D20; BULL-T16-D12
- **121:** T20-S11-BULL; S20-T17-BULL; T17-S20-BULL; S17-T18-BULL; T17-T20-D5
- **120:** S20-T20-D20; S20-BULL-BULL
- **119:** S19-T20-D20
- **118:** S20-T20-D19; T17-T17-D8; S17-T17-BULL
- **117:** S20-T19-D20
- **116:** S19-T19-D20; S20-T20-D18
- **115:** S19-T20-D18; S20-T19-D19
- **114:** S20-T18-D20
- **113:** S19-T18-D20
- **112:** S20-T20-D16; T20-S20-D16
- **111:** S19-T20-D16; T20-S11-D20; S20-T17-D20
- **110:** T20-S10-D20; S20-T18-D18
- **109:** S20-T19-D16
- **108:** T20-S8-D20; S20-T20-D14; T18-S14-D20
- **107:** T19-S10-D20; S19-T20-D14
- **106:** S20-T18-D16
- **105:** T19-S8-D20; S19-T18-D16; T20-S5-D20; 25-D20-D20
- **104:** S16-T20-D14; T18-S10-D20
- **103:** T19-S6-D20; S19-T20-D12; T19-S10-D18; T17-S12-D20
- **102:** T16-S14-D20; S16-T18-D16
- **101:** S20-T19-D12
- **100:** S20-T20-D10; S20-D20-D20
- **99:** S19-T20-D10; T17-S16-D16
- **98:** S20-T18-D12
- **97:** S19-T18-D12
- **96:** S20-T16-D14
- **95:** S19-T16-D14; S19-D19-D19
- **94:** S18-T16-D14
- **93:** S19-T14-D16
- **92:** S20-T16-D12
- **91:** S17-T14-D16
- **89:** S19-T20-D5
- **88:** S20-T18-D7
- **87:** S17-T20-D5
- **86:** S18-T18-D7
- **85:** S15-T20-D5
- **84:** S20-T14-D11
- **83:** S17-T16-D9; BULL-S17-D8
- **82:** S14-T18-D7; 25-S17-D20
- **81:** S19-T12-D13; T15-D18
- **80:** S20-S20-D20; D20-D20
- **79:** S19-S20-D20
- **78:** S18-S20-D20
- **77:** S19-S18-D20; T15-D16
- **76:** S16-S20-D20; D18-D20
- **73:** S19-S14-D20; T15-D14; T11-D20
- **72:** T20-D6; D18-D18
- **71:** S13-S18-D20
- **70:** T18-D8; S18-S12-D20; S20-BULL
- **69:** S19-S10-D20; S19-BULL
- **68:** S12-S16-D20; S18-BULL
- **67:** S9-S18-D20; S17-BULL
- **66:** S10-S16-D20; S16-BULL
- **65:** S15-BULL
- **64:** S16-S16-D16; T8-D20; D16-D16; S14-BULL; S16-S8-D20
- **63:** S17-S6-D20; S13-BULL
- **62:** S10-S12-D20; T18-D4; S12-BULL
- **61:** T7-D20; S11-BULL
- **56:** T16-D4
- **52:** T12-D8
- **50:** BULL
- **42:** S6-D18
- **39:** S19-D10
- **35:** S19-D8
- **33:** S17-D8
- **31:** S15-D8
- **29:** S13-D8; S5-D12
- **27:** S7-D10
- **25:** S9-D8
- **23:** S7-D8
- **21:** S13-D4; S5-D8
- **19:** S3-D8
- **17:** S9-D4
- **15:** S7-D4
- **13:** S5-D4
- **10:** S2-D4
- **6:** S2-D2

Total: 167 additional routes across 102 scores.

## Additional routes from iforwms.github.io/checkouts

Source: https://iforwms.github.io/checkouts/ — crawled for this review. Only complete checkout routes were considered; shorthand set-up entries such as `T20-45` (first dart plus remaining score) and scores above 170 were excluded. The following routes were not present in `app/outchart.json` or already recorded above:

- **41:** S17-D12
- **37:** S17-D10

Other complete routes listed there were already in the app or already recorded from 99darts (for example 15: S11-D2, 19: S3-D8, 21: S19-D1, 33: S17-D8, 52: T16-D2).

## Additional routes from Darts Checkout Assistant

Source: https://dartscheckoutassistant.com/ — crawled all 162 individual score pages under `/the-outs/`; parsed route codes were validated to sum to their scores. Most routes were already in the app or already recorded above. The following routes were not present in `app/outchart.json` or already recorded above:

- **122:** S18-T18-BULL
- **75:** S17-S18-D20; T13-D18
- **74:** S14-S20-D20
- **72:** S16-S16-D20

## Exhaustive math audit

Generated every ordered 1–3 dart sequence (tokens `S1`–`S20`, `D1`–`D20`, `T1`–`T20`, `25`, `BULL`) ending in a double or bull and summing to its score:

- Total mathematically possible routes for 2–170: **82,047** (21 one-dart, 1,302 two-dart, 80,724 three-dart). Bogeys 159, 162, 163, 165, 166, 168, 169 have none.
- Routes currently in the app: **336**.
- Routes in the app plus everything parsed from this markdown backlog: **510**.
- Missing versus that union: **81,537**.

Even after sensible filters — no early doubles before the final dart, and a setup first dart (treble 9+ or bull) for scores above 40 — there are **19,811** possible routes and **19,445** missing. Most missing combinations are arbitrary permutations or low-percentage waste sequences that no checkout chart recommends. Literal exhaustive inclusion would make the tap-to-cycle UI impractical, so future additions should remain source-backed/curated rather than purely combinatorial.
