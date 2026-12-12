# Weather windows and downtime: what drives them in each ocean

Guidance for any site, in any ocean. Read it before setting up an operations (weather-window
and downtime) study, to know which season, which kind of sea and which limits will decide
workability, and what to check in the site's own record. The method is in
[`../operations.md`](../operations.md) (KB page of the `operations` workflow; spec in
[`../../specs/operations.md`](../../specs/operations.md)).

These are offshore, basin-scale patterns. Local exposure (headlands, islands, reefs, shelf
width, breakwaters) can change them completely, so always compute downtime from the site's
own hourly record and limits. Never carry one site's numbers to another.

**Source status** (same meaning as in [`../references.bib`](../references.bib)):
**verified** means the title, venue and DOI were checked on a publisher, catalogue or agency
page (2026-12-12), and the statement was checked against the abstract or text.
**General knowledge** means it is standard textbook knowledge in coastal and metocean work
but was not checked against a source for this page. Treat it as a starting point to
confirm with the site's record.

---

## 1. Global patterns that hold everywhere

1. **Swell dominates the world's oceans.** At low latitudes swell is close to 100% of the
   time. Wind sea matters most in the extratropical storm belts, in coastal jets and in the
   Indian monsoon [Semedo et al. 2011, verified].
2. **The hemispheres have opposite seasons.** Swell occurrence peaks in each hemisphere's
   summer, and storms in its winter. A global average hides this, so a site's season is set
   by its hemisphere and by which storm belt it faces [Semedo et al. 2011, verified].
3. **The Southern Ocean is the roughest ocean all year**, mainly because its winds stay
   strong. Its swell reaches the Indian, South Pacific and South Atlantic Oceans, and in the
   austral winter also the North Pacific [Young 1999, verified].
4. **West coasts are usually rougher than east coasts** because the generating fetches are
   longer [Young 1999, verified].
5. **Swell pools.** There are three tongue-shaped zones of swell dominance in the eastern
   tropical Pacific, Atlantic and Indian Oceans. The Pacific and Atlantic tongues bend far
   north in the boreal summer. Strong wind-sea growth is found in the northwest Pacific,
   northwest Atlantic, Southern Ocean and the Mediterranean [Chen et al. 2002, verified].
6. **Persistence depends on sampling.** Window and stoppage lengths change with the record
   interval, so persistence must come from hourly data [Jenkins 2002, title and journal
   verified, no DOI].

What this means for any study: the limiting variable is often the **period** on swell
coasts (moored and floating plant respond to long swell). On fetch-limited wind-sea coasts Hs
and wind rise together, so a wind limit adds downtime only when it is stricter than the Hs
limit already implies; set both from the operation, not from the region.

---

## 2. By ocean basin and regime

| Region or regime | Rough season | Dominant sea | Limits that usually decide downtime | Check in the record | Sources |
|---|---|---|---|---|---|
| **North Atlantic and North Pacific, mid-latitudes** (storm tracks, about 35–65°N) | Boreal winter, about Oct/Nov to Mar | Wind sea and young swell in winter; calmer, swell-dominated summer | Hs and wind; long winter stoppages | Winter P90 waiting time; interannual spread (strong year-to-year variation) | Semedo 2011, Young 1999 (verified, for hemisphere seasons); months are general knowledge |
| **Southern Ocean** (about 40–65°S) | All year, worst in austral winter (about Jun to Aug) | Wind sea and swell from persistent westerlies | Hs and wind almost always binding; few windows of 24 h or more | Window counts for TR of 24 to 72 h; whether any month is workable | Young 1999 (verified); austral-winter peak follows Semedo 2011's opposite hemisphere cycles |
| **Coasts facing the Southern Ocean swell** (south coasts of Java, Bali, Nusa Tenggara and Sumatra's west coast, Western Australia, Chile and Peru, southwest Africa, south Brazil) | Austral winter, about May to Oct | Long-period swell (Tp often above 14 s) all year | Hs **and** Tp (`tp_min` or `tp_max` for moored or floating plant); direction sector if a headland shelters part of the swell | Monthly share with and without a period limit | Young 1999 (verified, swell spread); worked example below |
| **Tropical eastern-ocean swell pools** (eastern tropical Pacific, Atlantic and Indian Oceans) | Swell present all year; the tongues move north in boreal summer | Remote swell, little local wind sea | Tp and swell direction; Hs often moderate | Period limits; swell direction sectors | Chen 2002 (verified) |
| **Trade-wind belts** (about 10–25° N and S, e.g. Caribbean, Hawaii, Pacific islands, Mascarene Islands) | Steady most of the year; trade winds strongest in winter of each hemisphere (general knowledge) | Steady trade-wind sea plus swell from another direction | Wind and Hs; direction sectors (lee and windward sides differ) | Sector limits; lee vs windward points | Semedo 2011 notes wind-sea peaks along trade-wind latitudes (verified); seasons general knowledge |
| **North Indian Ocean monsoon** (Arabian Sea, Bay of Bengal) | SW monsoon, Jun to Sep | Monsoon wind sea in Jun–Sep; Southern Hemisphere swell the rest of the year | Hs and wind in the monsoon; period limits outside it | Monsoon months vs the rest; the monsoon onset date varies by year | Eastern Arabian Sea mean Hs about 2.7 m in Jun–Sep, about 1 m Feb–May and 0.7 m Oct–Jan [Anoop et al. 2016, verified, citing earlier work]; Semedo 2011 (verified) for monsoon wind sea |
| **Maritime Continent seas and South China Sea** (Java, Flores, Banda and Sulu Seas, Gulf of Thailand, South China Sea) | NW/NE monsoon, about Nov/Dec to Mar; SE/SW monsoon, about Jun to Sep, in some seas | Short-period, fetch-limited wind sea following the monsoon | Low small-craft Hs limits; wind only where it is stricter than the Hs limit implies (Hs and wind are coupled) | Monsoon months, including a weaker second monsoon peak; short-Tp limits | NE-monsoon high waves in the deep northern South China Sea [Qi and Wang 2020, verified]; months general knowledge; worked example below |
| **Mediterranean** | Winter, about Oct to Mar | Wind sea, short fetch, fast-rising local wind events | Wind and Hs; quick onset, so the forecast matters (alpha factor) | Stoppage lengths are short but frequent; P90 waiting time | Wind-sea dominated [Chen 2002, verified]; season and local-wind regimes general knowledge |
| **North Sea and Baltic Sea** | Autumn and winter; Baltic extremes (Hs ≥ 7 m) all in Sep to Apr, 84% in Nov to Jan | Wind sea; little swell in the Baltic | Hs and wind; sea ice in the northern Baltic | Baltic: ice cover stops waves and buoys (Bay of Bothnia mean Hs about 30% lower when ice time is counted; buoys out about Dec/Jan to May) | Baltic: Björkqvist et al. 2018 (verified); North Sea: general knowledge |
| **Persian (Arabian) Gulf** | Summer shamal (June high winds) and winter shamal (gusts peak in February) | Short-fetch wind sea from NW shamal winds | Wind and gusts; Hs moderate | Wind limits, including gusts if the operation is gust-sensitive | Owlad et al. 2022 (verified) |
| **Tropical cyclone coasts** (see section 3) | The basin's cyclone season | Calm or monsoon seas broken by short, severe cyclone events | Long stoppages and evacuation lead time rather than mean Hs | P90 waiting time, longest stoppage per year, interannual P10; check whether ERA5 resolves the cyclone cores | AOML TC FAQ (verified); see `docs/kb/design-waves.md` on ERA5 and cyclones |
| **Polar and marginal-ice seas** (Arctic, Antarctic margins, Sea of Okhotsk, Hudson Bay) | Open-water season only | Wind sea in the open-water season | Ice presence first, then Hs and wind | Mask ice-covered hours (the record may show low Hs under ice); ice in SWAN in `docs/kb/vegetation-mud-ice.md` | General knowledge |

Not covered yet: Red Sea, Black Sea, Caspian Sea, Great Lakes, Gulf of Mexico outside the
cyclone season, and the West African monsoon coast. Add a row when a source is checked.

---

## 3. Tropical cyclone seasons by basin

From the NOAA AOML Hurricane Research Division tropical cyclone FAQ (verified 2026-12-12):

| Basin | Season | Peak |
|---|---|---|
| North Atlantic | 1 Jun to 30 Nov (official) | early to mid Sep |
| Northeast Pacific | 15 May to 30 Nov (official); activity late May/early Jun to late Oct/early Nov | late Aug to early Sep |
| Northwest Pacific | all year (no official season); main season Jul to Nov; minimum Feb to mid-Mar | late Aug to early Sep |
| North Indian | Apr to Dec | double peak, May and Nov |
| Southwest Indian | late Oct/early Nov to May | double peak, mid-Jan and mid-Feb to early Mar |
| Australian / Southeast Indian | late Oct/early Nov to May | double peak, mid-Jan and mid-Feb to early Mar (stronger Feb lull) |
| Australian / Southwest Pacific | late Oct/early Nov to early May | late Feb or early Mar |

For operations, a cyclone basin means: report the worst-month P90 waiting time and the longest
stoppage per year next to the mean, plan the evacuation lead time as part of the contingency
(`contingency_h`), and check the record for named events (IBTrACS best tracks are the usual
source; not yet wired into `swan-agent`).

---

## 4. Choosing limits and outputs by regime

| Regime | Limits to ask the user for | Outputs to put first |
|---|---|---|
| Swell coast | `hs_max`, `tp_min` or `tp_max`, swell sector | Monthly workable share with and without the period limit |
| Wind-sea or monsoon sea | `hs_max`, `wind_max`, short-period limits for small craft | Monsoon-month downtime; waiting time |
| Storm-track or Southern Ocean | `hs_max`, `wind_max`, TR with contingency | Window counts for TR; P90 waiting time; interannual P10 |
| Cyclone basin | the above plus evacuation time in `contingency_h` | Longest stoppage per year; worst-month P90 waiting time |
| Ice-affected | ice presence plus Hs and wind | Open-water season length per year |

Limits always come from the user (vessel, equipment, client criteria) with their source. The
workflow ships no default limits.

---

## 5. Worked examples (tests of the method, not defaults)

- **Swell coast facing the Southern Ocean:** Pelabuhan Ratu, West Java. Share of hours with
  Hs above 2.0 m at the offshore ERA5 cell, hourly 1979–2025, by month from Jan to Dec:
  21, 23, 18, 22, 50, 72, 86, 85, 74, 45, 17, 15%. Details in
  [`../sites/pelabuhanratu.md`](../sites/pelabuhanratu.md).
- **Sheltered monsoon sea:** Demak, Java Sea. The largest ERA5 Hs in 2023–2025 was about
  2.0 m (Tp 6.5 s), so a 2 m limit almost never stops work; small-craft Hs limits (0.5 to
  0.8 m) do. With hs_max 0.8 m, downtime is 42–43% in Jan–Feb and a second, smaller peak
  comes in Jul–Aug (SE monsoon). A 10 m/s wind limit added nothing, a 6 m/s one added about
  5 points of workable time: Hs and wind are coupled in a fetch-limited sea. Details in
  [`../sites/demak.md`](../sites/demak.md#weather-windows).

---

## 6. References

| Reference | Status |
|---|---|
| Semedo, A., Sušelj, K., Rutgersson, A., Sterl, A. (2011). A global view on the wind sea and swell climate and variability from ERA-40. *Journal of Climate* 24, 1461–1479. doi:10.1175/2010JCLI3718.1 | verified |
| Young, I. R. (1999). Seasonal variability of the global ocean wind and wave climate. *International Journal of Climatology* 19(9), 931–950. doi:10.1002/(SICI)1097-0088(199907)19:9<931::AID-JOC412>3.0.CO;2-O | verified |
| Chen, G., Chapron, B., Ezraty, R., Vandemark, D. (2002). A global view of swell and wind sea climate in the ocean by satellite altimeter and scatterometer. *Journal of Atmospheric and Oceanic Technology* 19(11), 1849–1859. doi:10.1175/1520-0426(2002)019<1849:AGVOSA>2.0.CO;2 | verified |
| Anoop, T. R., Sanil Kumar, V., Shanas, P. R., Glejin, J., Amrutha, M. M. (2016). Indian Ocean Dipole modulated wave climate of eastern Arabian Sea. *Ocean Science* 12, 369–378. doi:10.5194/os-12-369-2016 | verified (the seasonal Hs values are from its background section, citing Glejin et al. 2013) |
| Qi, P., Wang, A. (2020). Numerical simulation of tropical cyclone generated waves in South China Sea during winter monsoon surge. *Scientific Reports* 10. doi:10.1038/s41598-020-79204-2 | verified |
| Björkqvist, J.-V., Lukas, I., Alari, V., van Vledder, G. Ph., Hulst, S., Pettersson, H., Behrens, A., Männik, A. (2018). Comparing a 41-year model hindcast with decades of wave measurements from the Baltic Sea. *Ocean Engineering*. doi:10.1016/j.oceaneng.2018.01.048 | verified (volume and pages not checked) |
| Owlad, E., Stoffelen, A., Ghafarian, P., Gholami, S. (2022). Wind field and gust climatology of the Persian Gulf during 1988–2010 using in situ, reanalysis and satellite sea surface winds. *Regional Studies in Marine Science* 52. doi:10.1016/j.rsma.2022.102255 | verified |
| Jenkins, A. D. (2002). Wave duration/persistence statistics, recording interval, and fractal dimension. *International Journal of Offshore and Polar Engineering* 12(2), 109–113 (arXiv:physics/0107045) | title, journal, volume and pages verified; no DOI given |
| NOAA AOML Hurricane Research Division, Tropical Cyclone FAQ G1, "When is hurricane season?" (https://www.aoml.noaa.gov/hrd/tcfaq/G1.html) | verified (agency web page) |

Jenkins (2002) is in [`../references.bib`](../references.bib) (`jenkins2002wave`), cited from the
`operations` page; the others are listed here only.
