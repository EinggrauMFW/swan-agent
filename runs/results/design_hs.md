Design Hs (m) from 37 SWAN storm runs and 800 ERA5 storms over 47.0 years.
Return period = mean time between exceedances. Intervals: 90% bootstrap, incl. transfer scatter.

| point | T (yr) | GEV (annual max) | 90% | GPD (peaks) | 90% |
|---|---|---|---|---|---|
| OFFSHORE | 1 | 3.70 | 3.62-3.77 | 3.71 | 3.68-3.79 |
| OFFSHORE | 10 | 4.30 | 4.12-4.51 | 4.28 | 4.14-4.48 |
| OFFSHORE | 50 | 4.69 | 4.28-5.10 | 4.66 | 4.28-4.97 |
| OFFSHORE | 100 | 4.85 | 4.34-5.40 | 4.81 | 4.32-5.19 |
| BAYCENTRE | 1 | 2.51 | 2.44-2.57 | 2.56 | 2.54-2.64 |
| BAYCENTRE | 10 | 3.02 | 2.91-3.21 | 3.02 | 2.96-3.23 |
| BAYCENTRE | 50 | 3.39 | 3.12-3.81 | 3.36 | 3.10-3.63 |
| BAYCENTRE | 100 | 3.56 | 3.18-4.10 | 3.51 | 3.14-3.81 |
| UJUNGGENT | 1 | 3.17 | 3.09-3.25 | 3.19 | 3.15-3.26 |
| UJUNGGENT | 10 | 3.80 | 3.61-3.95 | 3.76 | 3.62-3.93 |
| UJUNGGENT | 50 | 4.13 | 3.76-4.41 | 4.09 | 3.76-4.35 |
| UJUNGGENT | 100 | 4.25 | 3.80-4.59 | 4.21 | 3.80-4.53 |
| PRATU_PORT | 1 | 1.44 | 1.34-1.49 | 1.42 | 1.43-1.60 |
| PRATU_PORT | 10 | 1.74 | 1.82-2.01 | 1.79 | 1.91-2.19 |
| PRATU_PORT | 50 | 1.82 | 1.95-2.28 | 1.89 | 2.03-2.37 |
| PRATU_PORT | 100 | 1.84 | 1.98-2.38 | 1.91 | 2.06-2.43 |
| PORT_SHORE | 1 | 1.41 | 1.31-1.45 | 1.40 | 1.40-1.52 |
| PORT_SHORE | 10 | 1.69 | 1.75-1.93 | 1.72 | 1.84-2.05 |
| PORT_SHORE | 50 | 1.76 | 1.88-2.20 | 1.80 | 1.95-2.25 |
| PORT_SHORE | 100 | 1.78 | 1.91-2.31 | 1.82 | 1.98-2.31 |
| CIMAJA | 1 | 1.56 | 1.48-1.58 | 1.57 | 1.57-1.65 |
| CIMAJA | 10 | 1.77 | 1.80-1.95 | 1.77 | 1.87-2.01 |
| CIMAJA | 50 | 1.85 | 1.91-2.18 | 1.85 | 1.95-2.18 |
| CIMAJA | 100 | 1.87 | 1.94-2.27 | 1.87 | 1.97-2.24 |
| CIMAJA_SHORE | 1 | 1.56 | 1.49-1.59 | 1.57 | 1.58-1.66 |
| CIMAJA_SHORE | 10 | 1.79 | 1.81-1.97 | 1.79 | 1.88-2.03 |
| CIMAJA_SHORE | 50 | 1.90 | 1.94-2.24 | 1.90 | 1.96-2.22 |
| CIMAJA_SHORE | 100 | 1.95 | 1.97-2.35 | 1.93 | 1.98-2.30 |
| CISOLOK | 1 | 1.16 | 1.12-1.18 | 1.17 | 1.17-1.22 |
| CISOLOK | 10 | 1.34 | 1.34-1.45 | 1.34 | 1.37-1.49 |
| CISOLOK | 50 | 1.43 | 1.41-1.64 | 1.43 | 1.43-1.63 |
| CISOLOK | 100 | 1.46 | 1.43-1.72 | 1.46 | 1.44-1.68 |

Transfer fits (log Hs_near = a + b log Hs_off + c log Tp + d cos dir + e sin dir):
| point | storms | terms | R2 | leave-one-out scatter | offshore Hs range |
|---|---|---|---|---|---|
| OFFSHORE | 37 | hs+tp+dir | 0.96 | 3% | 3.0-5.2 m |
| BAYCENTRE | 37 | hs+tp+dir | 0.95 | 5% | 3.0-5.2 m |
| UJUNGGENT | 37 | hs+tp+dir | 0.97 | 3% | 3.0-5.2 m |
| PRATU_PORT | 37 | hs+tp+dir | 0.94 | 14% | 3.0-5.2 m |
| PORT_SHORE | 37 | hs+tp+dir | 0.93 | 13% | 3.0-5.2 m |
| CIMAJA | 37 | hs+tp+dir | 0.91 | 10% | 3.0-5.2 m |
| CIMAJA_SHORE | 37 | hs+tp+dir | 0.90 | 11% | 3.0-5.2 m |
| CISOLOK | 37 | hs+tp+dir | 0.88 | 9% | 3.0-5.2 m |

Offshore ERA5 cell (same method, no transfer):
- GEV (annual maxima): 1 yr 3.59 m (3.54-3.66), 10 yr 4.14 m (3.95-4.32), 50 yr 4.58 m (4.11-5.04), 100 yr 4.79 m (4.16-5.44)
- GPD (peaks over threshold): 1 yr 3.58 m (3.54-3.63), 10 yr 4.12 m (3.93-4.29), 50 yr 4.52 m (4.10-4.88), 100 yr 4.69 m (4.16-5.18)
