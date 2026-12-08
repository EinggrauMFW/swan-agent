# Tide vs no tide on both grids
mkdir -p runs/results
python scripts/compare_tide.py runs/out/pratu_notide runs/out/pratu_tide -o runs/results/harbour --grid pratu_harb
python scripts/compare_tide.py runs/out/pratu_notide runs/out/pratu_tide -o runs/results/bay --grid pratu_bay
