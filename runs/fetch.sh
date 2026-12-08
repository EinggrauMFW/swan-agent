# Data for the Pelabuhan Ratu runs (into data/, which the requests read as ../data)
B="105.8 -7.7 106.9 -6.8"
python -m swanagent.fetch gmrt --bbox $B -o data/gmrt_pelabuhanratu.asc
python -m swanagent.fetch era5 --bbox $B --start 2024-03-08T00:00 --end 2024-03-14T00:00 -o data/era5_pelabuhanratu_202403.nc
python -m swanagent.fetch tide --bbox $B --start 2024-03-08T00:00 --end 2024-03-14T00:00 --kind htp -o data/stofs_htp_pratu_202403.nc
head -6 data/gmrt_pelabuhanratu.asc
