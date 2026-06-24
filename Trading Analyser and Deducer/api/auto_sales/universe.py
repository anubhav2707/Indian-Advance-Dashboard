"""
Auto-sales universe: Indian listed automakers that publish monthly
sales / dispatch / production volume press releases on BSE.

scrip_cd  -> BSE security code (used by the AnnSubCategoryGetData API)
symbol    -> NSE-style ticker (for cross-linking to the rest of the platform)
group     -> coarse vehicle class, used for ordering the master sheet
All scrip codes verified live against api.bseindia.com (Jun 2026).
"""
from __future__ import annotations
from typing import List, Dict

# Order mirrors the master compilation sheet (2W/3W -> PV -> CV -> Tractor).
AUTO_STOCKS: List[Dict] = [
    # --- Two / three wheelers ---
    {"scrip_cd": 500182, "symbol": "HEROMOTOCO", "name": "Hero MotoCorp",            "group": "2W/3W"},
    {"scrip_cd": 532977, "symbol": "BAJAJ-AUTO", "name": "Bajaj Auto",               "group": "2W/3W"},
    {"scrip_cd": 532343, "symbol": "TVSMOTOR",   "name": "TVS Motor",                "group": "2W/3W"},
    {"scrip_cd": 505200, "symbol": "EICHERMOT",  "name": "Eicher Motors",            "group": "2W/CV"},  # Royal Enfield + VECV
    {"scrip_cd": 531795, "symbol": "ATULAUTO",   "name": "Atul Auto",                "group": "3W"},
    # --- Passenger vehicles ---
    {"scrip_cd": 532500, "symbol": "MARUTI",     "name": "Maruti Suzuki",            "group": "PV"},
    {"scrip_cd": 544274, "symbol": "HYUNDAI",    "name": "Hyundai Motor India",      "group": "PV"},
    {"scrip_cd": 500520, "symbol": "M&M",        "name": "Mahindra & Mahindra",      "group": "PV/CV/Tractor"},
    {"scrip_cd": 500570, "symbol": "TATAMOTORS", "name": "Tata Motors Passenger Vehicles", "group": "PV"},
    # --- Commercial vehicles ---
    {"scrip_cd": 544569, "symbol": "TMLCV",      "name": "Tata Motors (Commercial Vehicles)", "group": "CV"},
    {"scrip_cd": 500477, "symbol": "ASHOKLEY",   "name": "Ashok Leyland",            "group": "CV"},
    {"scrip_cd": 500033, "symbol": "FORCEMOT",   "name": "Force Motors",             "group": "CV/PV"},
    {"scrip_cd": 505192, "symbol": "SMLISUZU",   "name": "SML Mahindra (SML Isuzu)", "group": "CV"},
    # --- Tractors / farm equipment ---
    {"scrip_cd": 500495, "symbol": "ESCORTS",    "name": "Escorts Kubota",           "group": "Tractor"},
    {"scrip_cd": 531266, "symbol": "VSTTILLERS", "name": "VST Tillers Tractors",     "group": "Tractor"},
]

BY_SCRIP: Dict[int, Dict] = {s["scrip_cd"]: s for s in AUTO_STOCKS}
BY_SYMBOL: Dict[str, Dict] = {s["symbol"]: s for s in AUTO_STOCKS}


def get(scrip_cd: int) -> Dict | None:
    return BY_SCRIP.get(int(scrip_cd))
