# Multi-strategie live-executor met één gedeelde positie

Datum: 2026-12-21 · Status: gebouwd, wacht op uitrol (Mac `git pull` + herstart)

## Intentie en waarom
Meer trades per dag op het echte Topstep-Combine-account, zonder het risico te stapelen. Tot nu draaide de
executor één strategie (orb:MES, ~1 trade/dag). Door meerdere verschillende strategieën tegelijk de markt te
laten analyseren komen er meer kansen per dag, terwijl een harde regel het risico begrenst.

## Doelen
- Tot 5 strategieën tegelijk live op het echte account.
- **Altijd maar één positie open** (één entry/stop/target). Een nieuwe entry alleen als het hele account plat is.
- De strategieën zijn "het beste": robuust (positief in zowel de 44-daagse backtest als de live-terugblik) en
  gekozen op basis van hun échte gecombineerde gedrag onder de gate, niet op losse labcijfers.

## Niet-doelen / anti-doelen
- Geen hoogfrequente scalpers: die zijn als groep verlieslatend na kosten. Meer trades komt uit het stapelen van
  meerdere robuuste ~1x/dag-strategieën op verschillende markten/tijden.
- De BTC/ETH naked-zone-bot wordt niet geraakt.
- Geen meerdere strategieën op dezelfde markt (dan heeft de ene positie geen eenduidige eigenaar).

## Constraints
- 100K DLL Combine: doel $6.000, trailing MLL $3.000, daglimiet $2.000, max 10 mini's. Inzet $400/trade.
- REST-only, orders alleen vanaf de Mac, Auto OCO Brackets aan.

## Dag-stops (winst én verlies)
`entry_blocked()` stopt nieuwe entries voor de rest van de dag zodra de account-brede gerealiseerde dag-P&L de
daglimiet nadert (verlies) of, alleen in de evaluatiefase, de `day_target` raakt (+$3.000, legt de dagwinst vast en
houdt de beste dag klein voor de consistency-regel). De P&L wordt gemeten sinds middernacht ET, dus over alle
strategieën samen. Een lopende trade loopt door op haar eigen bracket. Bij funded: `day_target` op None.

## Afwegingen (gekozen: B)
- **A — alles op één markt (MES):** de 1-positie-gate werkt vanzelf per contract, minimale code, maar
  strategieën op dezelfde markt correleren.
- **B — spreiding over markten met een globale account-flat-gate (gekozen):** meer onafhankelijke edges en meer
  trades/dag, mits de set op sessietijd gespreid is zodat een vroeg-openende markt de rest niet starveert.
  Vereist een expliciete globale gate + eigenaarschap van de ene positie.

De letterlijke "top-5 op rang" verloor in de gegate hersimulatie 16R aan onderlinge blokkade; de gekozen set is
daarom geselecteerd op gecombineerde gegate-prestatie én robuustheid.

## Gekozen set (`EXECUTOR.strategies`)
orb:MES · orb:MGC · orb:SIL · ema_cross:M2K · bollinger:MNQ — alle positief in backtest én terugblik, op vijf
verschillende markten. Gegate hersimulatie over de 8 live-dagen: ~3,9 trades/dag, alle 5 dragen bij.

De eerste opzet had orb:MYM als vierde ORB; die botste 's ochtends met orb:MGC (09:40 vs lange hold) en werd 5 van de
8 keer geblokkeerd. Vervangen door ema_cross:M2K, dat ~13:30 vuurt (overdag, als de ochtend-ORB's klaar zijn): meer
trades en beter over de dag verspreid, tegen iets lagere totale R (orb:MYM's zeldzame grote trendwinner ingeruild voor
frequentie). Les: onder de gate telt wannéér een strategie vuurt net zo zwaar als haar losse edge.

## Wat er in code verandert
- `config.py`: `EXECUTOR.strategies` = de 5.
- `executor.py`:
  - `Executor.account_flat(account)`: plat alleen als geen positie op énig contract en geen werkende order; plus
    `opened_this_tick` zodat niet twee strategieën in dezelfde 5-min-cyclus openen.
  - `step()`: entry-tak krijgt `and self.account_flat(account)`.
  - `run()`: `opened_this_tick` reset per cyclus.
  - `report()`: account-cijfers één keer berekend (niet per strategie); `strategies[0]` (de account-weergave die de
    widget leest) draagt de ene live positie, ongeacht welke strategie hem bezit.

## Overgelaten / let op
- "Robuust" = 44 + 8 dagen, geen jaren. $-bedragen zijn indicatief, niet beloofd.
- Nieuwe strategieën altijd op een eigen markt houden (eenduidige eigenaar van de positie).
- Uitrol: op de Mac `git pull` + `./executor.sh restart`. Daarna begint het echte account met deze 5.
