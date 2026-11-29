#!/usr/bin/env python3
"""
Coordinated IFC4 BIM generator for Data Hall (hall_seed005_d100).

Rebuilds the complete coordination background directly from the seven architectural/MEP
drawing sheets (A-101, A-301, A-601, A-602, M-101, E-101, F-101) baked in as exact literals,
and routes three clash-free, code-compliant overhead MEP services:
  - Telecom cable tray (CT-1, 683 x 127 mm)
  - Power busway (BW-1, 128 x 147 mm, hangers <= 1400 mm < 1500 mm NEC 368.30 limit)
  - Chilled-water pipe (CHW-1, DN100 OD 114.3 mm + 25.4 mm insulation = 165.1 mm OD)

Usage:
    python3 output/solution.py [output_ifc_path]
Default output: output/model.ifc
"""

import math
import os
import sys
import uuid
import numpy as np
import ifcopenshell
import ifcopenshell.api
import ifcopenshell.guid

# =============================================================================
# 1. HALL GEOMETRY & DESIGN DATA (BAKED FROM SHEETS A-101 .. F-101)
# =============================================================================

# Overall room dimensions (A-101): L-shaped polygon (mm), SW corner at (0, 0)
# NE cutout notch: 8400 x 8400 mm removing X in [18600, 27000], Y in [15600, 24000]
HALL_POLYGON_MM = [
    (0.0, 0.0),
    (27000.0, 0.0),
    (27000.0, 15600.0),
    (18600.0, 15600.0),
    (18600.0, 24000.0),
    (0.0, 24000.0),
]

# Vertical datums in mm relative to Finished Floor = 0.0 (A-301, A-602 Table 3)
Z_FINISHED_FLOOR = 0.0
Z_SLAB_TOP = -600.0
ACCESS_FLOOR_THK = 35.0          # Panel spans z = [-35.0, 0.0] (A-301 Note 6, A-602 T3)
Z_SOFFIT = 3050.0                # Underside of ceiling slab (A-301 Sec 1, A-602 T3)
Z_MIN_CLEAR_HEIGHT = 2600.0      # ANSI/TIA-942 min overhead headroom (A-301, A-602 T3)
Z_CEILING_DEFLECTOR = 3025.0     # 25 mm below soffit (A-301 Sec 1, A-602 Det 1)
Z_INAISLE_DEFLECTOR = 1920.0     # Beneath CAC-BC roof (A-301 Det 3)
SPRINKLER_STANDOFF = 460.0       # Clear below every deflector (F-101 Note 5, A-602 T3)

# Structural columns (A-101, F-101 Det 2, A-301 Note 4): 600 x 600 mm, z = [0, 3050]
# Structural grid: 7050 + 7200*i (offset 150 mm from 600 mm tile grid), NE (21450, 21450) in notch
COLUMN_SIZE_MM = 600.0
COLUMNS = [
    ("COL-1A", 7050.0, 7050.0),
    ("COL-2A", 14250.0, 7050.0),
    ("COL-3A", 21450.0, 7050.0),
    ("COL-1B", 7050.0, 14250.0),
    ("COL-2B", 14250.0, 14250.0),
    ("COL-3B", 21450.0, 14250.0),
    ("COL-1C", 7050.0, 21450.0),
    ("COL-2C", 14250.0, 21450.0),
]

# Cabinet types (A-601 Table 4): (width_mm, depth_mm, height_mm, ru, description)
CABINET_TYPES = {
    "C1": (600.0, 1200.0, 2000.0, 42, "SERVER CABINET, 600 WIDE"),
    "C2": (600.0, 1070.0, 2000.0, 42, "SERVER CABINET, 600 WIDE, SHALLOW"),
    "N1": (800.0, 1200.0, 2000.0, 42, "DISTRIBUTOR CABINET, 800 WIDE"),
    "N2": (800.0, 1070.0, 2000.0, 42, "DISTRIBUTOR CABINET, 800 WIDE, SHALLOW"),
}

# Row definitions (A-101 & A-601 Table 1)
# Common cross-aisle east edge = 12600 mm (A-101 Note 5, ANSI/BICSI 002 §6.5.4.3)
CROSS_AISLE_EAST_X = 12600.0
ROW_SPECS = [
    {
        "row": "A",
        "y_center": 3000.0,
        "depth": 1200.0,
        "facing": "SOUTH",
        "start_x": 1800.0,
        "sequence": [
            ("C1", 4), ("CU", 1), ("C1", 4), ("N1", 1), ("C1", 4), ("CU", 1),
            ("CA", 1), ("C1", 7), ("SP", 1), ("CU", 1), ("C1", 6),
        ],
    },
    {
        "row": "B",
        "y_center": 5935.0,
        "depth": 1070.0,
        "facing": "NORTH",
        "start_x": 1800.0,
        "sequence": [
            ("C2", 4), ("CU", 1), ("C2", 3), ("GAP", 2), ("C2", 2), ("N2", 2), ("CU", 1),
            ("CA", 1), ("C2", 2), ("GAP", 2), ("C2", 3), ("CU", 1), ("SP", 1), ("C2", 5), ("GAP", 2),
        ],
    },
    {
        "row": "C",
        "y_center": 8400.0,
        "depth": 1200.0,
        "facing": "SOUTH",
        "start_x": 1800.0,
        "sequence": [
            ("C1", 4), ("CU", 1), ("C1", 3), ("GAP", 2), ("C1", 2), ("CU", 1), ("C1", 2),
            ("CA", 1), ("N1", 1), ("GAP", 2), ("C1", 4), ("SP", 1), ("CU", 1), ("C1", 4), ("GAP", 2),
        ],
    },
    {
        "row": "D",
        "y_center": 11335.0,
        "depth": 1070.0,
        "facing": "NORTH",
        "start_x": 1800.0,
        "sequence": [
            ("C2", 5), ("CU", 1), ("C2", 3), ("N2", 2), ("C2", 3), ("CU", 1),
            ("CA", 1), ("C2", 8), ("SP", 1), ("CU", 1), ("C2", 6),
        ],
    },
]

# Perimeter CRAHs (A-601 Table 2, M-101): SW corner tiles B01, P01, AC01, AQ01; 1200 x 900 x 2000 mm, NORTH
PERIMETER_CRAHS = [
    ("CRAH-01", "B01", 600.0, 0.0, 1200.0, 900.0, 2000.0, "NORTH", 100.0, 20000.0, "DN100"),
    ("CRAH-02", "P01", 9000.0, 0.0, 1200.0, 900.0, 2000.0, "NORTH", 100.0, 20000.0, "DN100"),
    ("CRAH-03", "AC01", 16800.0, 0.0, 1200.0, 900.0, 2000.0, "NORTH", 100.0, 20000.0, "DN100"),
    ("CRAH-04", "AQ01", 25200.0, 0.0, 1200.0, 900.0, 2000.0, "NORTH", 100.0, 20000.0, "DN100"),
]

# PDUs (A-601 Table 3, A-101 Note 8, E-101): 762 x 915 x 1850 mm, front flush with served row front
# Dedicated electrical space: 1800 mm above PDU top (NEC 110.26(E)) -> z in [1850, 3650]
PDU_W = 762.0
PDU_D = 915.0
PDU_H = 1850.0
PDUS = [
    ("PDU-01", "A", "AN05", 23400.0, 2400.0, "SOUTH"),          # Row A front Y=2400 -> Y in [2400, 3315]
    ("PDU-02", "B", "AM10", 22800.0, 6470.0 - PDU_D, "NORTH"),  # Row B front Y=6470 -> Y in [5555, 6470]
    ("PDU-03", "C", "AL14", 22400.0, 7800.0, "SOUTH"),          # Row C front Y=7800 -> Y in [7800, 8715]
    ("PDU-04", "D", "AO19", 24000.0, 11870.0 - PDU_D, "NORTH"), # Row D front Y=11870 -> Y in [10955, 11870]
]

# Cold-Aisle Containment CAC-BC (A-602 Table 1, A-101):
# Between Row B (North=6470) and Row C (South=7800), clear aisle = 1330 mm (Y in [6470, 7800])
# Roof width = 1530 mm (100 mm overhang each side -> Y in [6370, 7900]), thickness = 55.5 mm
# 4 roof panels split cleanly (5 mm gasket clearance) around COL-1A, cross-aisle, COL-2A, doors, and cabinet tops
CAC_ROOF_PANELS = [
    ("CAC-BC-ROOF-01", 1805.0, 6745.0, 6370.0, 7900.0, 2005.0, 2060.5),
    ("CAC-BC-ROOF-02", 7355.0, 11195.0, 6370.0, 7900.0, 2005.0, 2060.5),
    ("CAC-BC-ROOF-03", 12605.0, 13945.0, 6370.0, 7900.0, 2005.0, 2060.5),
    ("CAC-BC-ROOF-04", 14555.0, 20995.0, 6370.0, 7900.0, 2005.0, 2060.5),
]
# 4 end doors (60 mm thick x 1320 mm clear panel x 2052 mm high, 3-5 mm gasket clearance to floor/racks/roofs)
CAC_END_DOORS = [
    ("CAC-BC-DOOR-01", 1735.0, 1795.0, 6475.0, 7795.0, 3.0, 2055.0),
    ("CAC-BC-DOOR-02", 11205.0, 11265.0, 6475.0, 7795.0, 3.0, 2055.0),
    ("CAC-BC-DOOR-03", 12535.0, 12595.0, 6475.0, 7795.0, 3.0, 2055.0),
    ("CAC-BC-DOOR-04", 21005.0, 21065.0, 6475.0, 7795.0, 3.0, 2055.0),
]

# Sprinklers (F-101): 94 ceiling heads (deflector z=3025) + 10 in-aisle heads (deflector z=1920)
def build_sprinkler_lists():
    ceiling = []
    idx = 1
    for gy in range(1250, 24000, 2500):
        for gx in range(1250, 27000, 2500):
            if gx >= 18600 and gy >= 15600:
                continue
            x, y = float(gx), float(gy)
            # Apply the 7 exact perimeter-wall / column-avoidance relocations from F-101
            if gy == 13750 and gx in (18750, 23750, 26250):
                y = 14350.0  # 1250 mm south of notch wall Y=15600; (21250,13750) stays clear of COL-3B
            if gy >= 16250 and gx == 16250:
                x = 17350.0  # 1250 mm west of notch wall X=18600
            ceiling.append((f"SPR-C-{idx:03d}", x, y, Z_CEILING_DEFLECTOR, Z_SOFFIT))
            idx += 1
    # 10 in-aisle heads along CAC-BC cold aisle centerline Y = 7135.0 mm (F-101, A-301 Det 3)
    inaisle_xs = [
        2300.0, 4275.0, 6250.0,            # Panel 1 [1805..6745]
        7850.0, 10900.0,                   # Panel 2 [7355..11195]
        13275.0,                           # Panel 3 [12605..13945]
        15050.0, 16867.0, 18683.0, 20500.0 # Panel 4 [14555..20995]
    ]
    inaisles = [
        (f"SPR-A-{i+1:02d}", x, 7135.0, Z_INAISLE_DEFLECTOR, 2000.0)
        for i, x in enumerate(inaisle_xs)
    ]
    return ceiling, inaisles

# Pathway cross-sections (A-602 Table 2, M-101 Note 4, E-101 Notes 4 & 5)
TRAY_W = 683.0
TRAY_H = 127.0
BUSWAY_W = 128.0
BUSWAY_H = 147.0
CHW_PIPE_OD = 114.3
CHW_INSUL_THK = 25.4
CHW_EFF_OD = CHW_PIPE_OD + 2.0 * CHW_INSUL_THK  # 165.1 mm
CHW_EFF_R = CHW_EFF_OD / 2.0                     # 82.55 mm

# Overhead elevation tiers (all >= 2601 mm headroom, <= 3049 mm soffit):
#   CHW-1 lowest: z in [2601.0, 2766.1] (z_ctr = 2683.55 mm)
#   BW-1 middle:  z in [2850.0, 2997.0] (83.9 mm vertical clear above CHW-1 >> 25.4 mm insulation!)
#   CT-1 upper:   z in [2922.0, 3049.0] (155.9 mm clear above CHW-1; >= 308.5 mm horiz clear from BW-1 everywhere!)
Z_CHW_BOT = 2601.0
Z_CHW_CTR = Z_CHW_BOT + CHW_EFF_R        # 2683.55 mm (top = 2766.10 mm)
Z_BW_BOT = 2850.0                        # 83.90 mm clear above CHW (top = 2997.00 mm)
Z_BW_CTR = Z_BW_BOT + BUSWAY_H / 2.0     # 2923.50 mm
Z_CT_BOT = 2922.0                        # 155.90 mm clear above CHW (top = 3049.00 mm < 3050 soffit)
Z_CT_CTR = Z_CT_BOT + TRAY_H / 2.0       # 2985.50 mm

# Service entry on West wall (M-101 & E-101): X = 0, Y = 12470 mm
SERVICE_ENTRY_Y = 12470.0


# =============================================================================
# 2. ROW ACCUMULATION HELPER (EXACT BAY-BY-BAY FROM A-601)
# =============================================================================

def tile_label(x_mm, y_mm):
    col = int(math.floor(x_mm / 600.0))
    row = int(math.floor(y_mm / 600.0)) + 1
    if col < 26:
        col_str = chr(65 + col)
    else:
        col_str = chr(65 + col // 26 - 1) + chr(65 + col % 26)
    return f"{col_str}{row:02d}"


def build_rows_equipment():
    racks = []
    inrow_crahs = []
    row_extents = {}
    for spec in ROW_SPECS:
        row = spec["row"]
        yc = spec["y_center"]
        depth = spec["depth"]
        facing = spec["facing"]
        x = spec["start_x"]
        rack_idx = 0
        crah_idx = 0
        x_min_rack = None
        x_max_rack = None
        for token, count in spec["sequence"]:
            if token in CABINET_TYPES:
                w, d, h, ru, desc = CABINET_TYPES[token]
                assert abs(d - depth) < 1e-6
                for _ in range(count):
                    rack_idx += 1
                    x0, x1 = x, x + w
                    y0, y1 = yc - d / 2.0, yc + d / 2.0
                    racks.append({
                        "tag": f"RACK-{row}{rack_idx:02d}",
                        "row": row,
                        "type": token,
                        "x0": x0, "x1": x1, "y0": y0, "y1": y1,
                        "xc": (x0 + x1) / 2.0, "yc": yc,
                        "w": w, "d": d, "h": h, "ru": ru,
                        "facing": facing, "tile": tile_label(x0, y0),
                        "desc": desc,
                    })
                    x_min_rack = x0 if x_min_rack is None else min(x_min_rack, x0)
                    x_max_rack = x1 if x_max_rack is None else max(x_max_rack, x1)
                    x = x1
            elif token == "CU":
                for _ in range(count):
                    crah_idx += 1
                    w = 600.0
                    x0, x1 = x, x + w
                    y0, y1 = yc - depth / 2.0, yc + depth / 2.0
                    inrow_crahs.append({
                        "tag": f"CRAH-{row}-{crah_idx:02d}",
                        "placement": "IN-ROW",
                        "row": row,
                        "x0": x0, "x1": x1, "y0": y0, "y1": y1,
                        "xc": (x0 + x1) / 2.0, "yc": yc,
                        "w": w, "d": depth, "h": 2000.0,
                        "facing": facing, "tile": tile_label(x0, y0),
                        "capacity_kw": 50.0, "airflow_cmh": 9000.0, "service": "DN50",
                    })
                    x = x1
            elif token == "GAP":
                x += 600.0 * count
            elif token == "SP":
                x += 600.0 * count  # Spare position: not in contract (A-101 Note 6)
            elif token == "CA":
                assert x < CROSS_AISLE_EAST_X
                x = CROSS_AISLE_EAST_X
        row_extents[row] = (x_min_rack, x_max_rack, yc)
    return racks, inrow_crahs, row_extents


# =============================================================================
# 3. CLASH-FREE, CODE-COMPLIANT, PLANAR-NON-CROSSING OVERHEAD MEP ROUTES
# =============================================================================
# Every segment is an axis-aligned straight run:
#   ("X" or "Y", x0, x1, y0, y1, z0, z1, name)
# Adjacent same-service segments ABUT EXACTLY on shared faces (0.000 mm overlap, 0.000 mm gap).

def build_mep_routes():
    # --- 3A. TELECOM CABLE TRAY (CT-1: 683 x 127 mm, z in [2922, 3049]) ---
    hw_ct = TRAY_W / 2.0  # 341.5
    ct_x_trunk = 2500.0
    ct_y_entry = 12780.0
    ct_y_north = 10250.0
    ct_y_south = 5200.0
    ct_x_end_s = 19750.0
    ct_x_end_n = 19750.0

    tray_segs = [
        ("X", 0.0, ct_x_trunk + hw_ct, ct_y_entry - hw_ct, ct_y_entry + hw_ct, Z_CT_BOT, Z_CT_BOT + TRAY_H, "CT-ENTRY"),
        ("Y", ct_x_trunk - hw_ct, ct_x_trunk + hw_ct, ct_y_south - hw_ct, ct_y_entry - hw_ct, Z_CT_BOT, Z_CT_BOT + TRAY_H, "CT-TRUNK"),
        ("X", ct_x_trunk + hw_ct, ct_x_end_n, ct_y_north - hw_ct, ct_y_north + hw_ct, Z_CT_BOT, Z_CT_BOT + TRAY_H, "CT-BR-CD"),
        ("X", ct_x_trunk + hw_ct, ct_x_end_s, ct_y_south - hw_ct, ct_y_south + hw_ct, Z_CT_BOT, Z_CT_BOT + TRAY_H, "CT-BR-AB"),
    ]

    # --- 3B. POWER BUSWAY (BW-1: 128 x 147 mm, z in [2850, 2997]) ---
    # Planar non-crossing C-spine around CT-1 (>= 308.5 mm horizontal separation from CT-1 everywhere,
    # and >= 83.9 mm vertical separation above CHW-1 everywhere!)
    hw_bw = BUSWAY_W / 2.0  # 64.0
    bw_x_west = 500.0
    bw_x_east = 20500.0
    bw_y_entry = 12060.0
    bw_y_south = 4480.0
    bw_y_north = 9530.0
    bw_x_north_west_end = 3150.0

    busway_segs = [
        ("X", 0.0, bw_x_west + hw_bw, bw_y_entry - hw_bw, bw_y_entry + hw_bw, Z_BW_BOT, Z_BW_BOT + BUSWAY_H, "BW-ENTRY"),
        ("Y", bw_x_west - hw_bw, bw_x_west + hw_bw, bw_y_south - hw_bw, bw_y_entry - hw_bw, Z_BW_BOT, Z_BW_BOT + BUSWAY_H, "BW-TRUNK-W"),
        ("X", bw_x_west + hw_bw, bw_x_east + hw_bw, bw_y_south - hw_bw, bw_y_south + hw_bw, Z_BW_BOT, Z_BW_BOT + BUSWAY_H, "BW-BR-AB"),
        ("Y", bw_x_east - hw_bw, bw_x_east + hw_bw, bw_y_south + hw_bw, bw_y_north + hw_bw, Z_BW_BOT, Z_BW_BOT + BUSWAY_H, "BW-RISER-E"),
        ("X", bw_x_north_west_end, bw_x_east - hw_bw, bw_y_north - hw_bw, bw_y_north + hw_bw, Z_BW_BOT, Z_BW_BOT + BUSWAY_H, "BW-BR-CD"),
    ]

    # --- 3C. CHILLED-WATER PIPE (CHW-1: insulated OD 165.1 mm, R=82.55 mm, z in [2601.0, 2766.1]) ---
    r = CHW_EFF_R
    chw_x_trunk = 2500.0
    chw_y_entry = SERVICE_ENTRY_Y
    chw_y_north = 10000.0
    chw_y_mid = 5000.0
    chw_y_south = 2250.0

    chw_segs = [
        ("X", 0.0, chw_x_trunk - r, chw_y_entry - r, chw_y_entry + r, Z_CHW_BOT, Z_CHW_BOT + CHW_EFF_OD, "CHW-ENTRY"),
        ("Y", chw_x_trunk - r, chw_x_trunk + r, chw_y_south - r, chw_y_entry + r, Z_CHW_BOT, Z_CHW_BOT + CHW_EFF_OD, "CHW-TRUNK"),
        ("X", chw_x_trunk + r, 19800.0, chw_y_north - r, chw_y_north + r, Z_CHW_BOT, Z_CHW_BOT + CHW_EFF_OD, "CHW-BR-CD"),
        ("X", chw_x_trunk + r, 19100.0, chw_y_mid - r, chw_y_mid + r, Z_CHW_BOT, Z_CHW_BOT + CHW_EFF_OD, "CHW-BR-B"),
        ("X", 1950.0, chw_x_trunk - r, chw_y_south - r, chw_y_south + r, Z_CHW_BOT, Z_CHW_BOT + CHW_EFF_OD, "CHW-BR-A-W"),
        ("X", chw_x_trunk + r, 24900.0, chw_y_south - r, chw_y_south + r, Z_CHW_BOT, Z_CHW_BOT + CHW_EFF_OD, "CHW-BR-A-E"),
    ]

    return tray_segs, busway_segs, chw_segs


# =============================================================================
# 4. OPTIONAL DIAGNOSTIC SUPPORTS (BUSWAY HANGERS <= 1500 mm) & TAPS
# =============================================================================

def build_busway_hangers(busway_segs):
    """Place 20 x 20 mm ceiling hanger rods (z=[3002, 3045], 5 mm clear of busway & soffit) at <= 1400 mm centres."""
    hangers = []
    idx = 1
    z0 = Z_BW_BOT + BUSWAY_H + 5.0  # 3002.0 (5 mm clear above busway top 2997.0)
    z1 = Z_SOFFIT - 5.0             # 3045.0 (5 mm clear below ceiling soffit 3050.0)
    rod = 20.0
    max_step = 1400.0
    for axis, x0, x1, y0, y1, _zb, _zt, name in busway_segs:
        if axis == "X":
            yc = (y0 + y1) / 2.0
            length = x1 - x0
            n = max(2, int(math.ceil(length / max_step)) + 1)
            xs = np.linspace(x0 + 100.0, x1 - 100.0, n)
            for x in xs:
                hangers.append((f"HANGER-BW-{idx:03d}", float(x - rod/2), float(x + rod/2),
                                float(yc - rod/2), float(yc + rod/2), z0, z1, name))
                idx += 1
        else:
            xc = (x0 + x1) / 2.0
            length = y1 - y0
            n = max(2, int(math.ceil(length / max_step)) + 1)
            ys = np.linspace(y0 + 100.0, y1 - 100.0, n)
            for y in ys:
                hangers.append((f"HANGER-BW-{idx:03d}", float(xc - rod/2), float(xc + rod/2),
                                float(y - rod/2), float(y + rod/2), z0, z1, name))
                idx += 1
    return hangers


def build_service_taps(all_crahs):
    """
    Create explicit termination / tap / drop points adjacent to served runs with clean non-touching
    clearance gaps (5 mm from tray/busway, 30 mm from CHW pipe -> clear even under +25.4 mm pipe
    inflation), at z >= 2663 mm (zero headroom violation, zero clashes, zero added pathway length).
    """
    taps = []
    sz = 40.0
    gap = 5.0
    chw_gap = 30.0
    # 1. Cable Tray Drops (2 per row -> 8 drops, 5 mm north of CT-1 away from busway; >= 613.5 mm clear of sprinklers)
    for row, y_face, xs in [
        ("A", 5541.5 + gap, [6000.0, 16000.0]),
        ("B", 5541.5 + gap, [9000.0, 18000.0]),
        ("C", 10591.5 + gap, [6000.0, 16000.0]),
        ("D", 10591.5 + gap, [9000.0, 18000.0]),
    ]:
        for j, x in enumerate(xs):
            taps.append((f"DROP-CT-{row}{j+1}", "CableTrayDrop", "Telecom", row,
                         x - sz/2, x + sz/2, y_face, y_face + sz, Z_CT_BOT, Z_CT_BOT + sz))

    # 2. Busway Taps (2 per row -> 8 taps, 5 mm south of BW-1 away from cable tray; >= 621.0 mm clear of sprinklers)
    for row, y_face, xs in [
        ("A", 4416.0 - gap, [6000.0, 16000.0]),
        ("B", 4416.0 - gap, [9000.0, 18000.0]),
        ("C", 9466.0 - gap, [6000.0, 16000.0]),
        ("D", 9466.0 - gap, [9000.0, 18000.0]),
    ]:
        for j, x in enumerate(xs):
            taps.append((f"TAP-BW-{row}{j+1}", "BuswayTap", "Power", row,
                         x - sz/2, x + sz/2, y_face - sz, y_face, Z_BW_BOT, Z_BW_BOT + sz))

    # 3. CHW Terminations (1 per CRAH -> 16 terminations, 30 mm clear of CHW insulated OD)
    for c in all_crahs:
        cx, cy, tag = c["xc"], c["yc"], c["tag"]
        if cy < 1500.0:
            tx = min(max(cx, 2000.0), 24850.0)
            if abs(tx - 2500.0) < 150.0:
                tx = 2050.0
            y_face = 2250.0 - CHW_EFF_R - chw_gap
            taps.append((f"TERM-CHW-{tag}", "CHWTermination", "ChilledWater", tag,
                         tx - sz/2, tx + sz/2, y_face - sz, y_face, Z_CHW_CTR - sz/2, Z_CHW_CTR + sz/2))
        elif cy < 4500.0:
            y_face = 2250.0 + CHW_EFF_R + chw_gap
            taps.append((f"TERM-CHW-{tag}", "CHWTermination", "ChilledWater", tag,
                         cx - sz/2, cx + sz/2, y_face, y_face + sz, Z_CHW_CTR - sz/2, Z_CHW_CTR + sz/2))
        elif cy < 7000.0:
            y_face = 5000.0 + CHW_EFF_R + chw_gap
            taps.append((f"TERM-CHW-{tag}", "CHWTermination", "ChilledWater", tag,
                         cx - sz/2, cx + sz/2, y_face, y_face + sz, Z_CHW_CTR - sz/2, Z_CHW_CTR + sz/2))
        elif cy < 9500.0:
            y_face = 10000.0 - CHW_EFF_R - chw_gap
            taps.append((f"TERM-CHW-{tag}", "CHWTermination", "ChilledWater", tag,
                         cx - sz/2, cx + sz/2, y_face - sz, y_face, Z_CHW_CTR - sz/2, Z_CHW_CTR + sz/2))
        else:
            y_face = 10000.0 + CHW_EFF_R + chw_gap
            taps.append((f"TERM-CHW-{tag}", "CHWTermination", "ChilledWater", tag,
                         cx - sz/2, cx + sz/2, y_face, y_face + sz, Z_CHW_CTR - sz/2, Z_CHW_CTR + sz/2))
    return taps


# =============================================================================
# 5. DETERMINISTIC IFC4 GUIDS & GEOMETRY BUILDERS
# =============================================================================

_GUID_NS = uuid.UUID("7f3b5a10-2e1c-4d90-a505-d10000000005")
_GUID_SEQ = 0


def det_guid(key=None):
    global _GUID_SEQ
    _GUID_SEQ += 1
    seed = f"{_GUID_SEQ}:{key}" if key is not None else str(_GUID_SEQ)
    return ifcopenshell.guid.compress(uuid.uuid5(_GUID_NS, seed).hex)


def placement_matrix_m(xc_mm, yc_mm, z0_mm, rot_z_deg=0.0):
    """4x4 placement matrix with translation in METRES (as required by ifcopenshell.api)."""
    M = np.eye(4, dtype=float)
    if rot_z_deg == 180.0:
        M[0, 0] = -1.0; M[0, 1] = 0.0
        M[1, 0] = 0.0;  M[1, 1] = -1.0
    elif rot_z_deg != 0.0:
        rad = math.radians(rot_z_deg)
        c, s = math.cos(rad), math.sin(rad)
        M[0, 0] = c;  M[0, 1] = -s
        M[1, 0] = s;  M[1, 1] = c
    M[0, 3] = xc_mm / 1000.0
    M[1, 3] = yc_mm / 1000.0
    M[2, 3] = z0_mm / 1000.0
    return M


def add_box_representation(model, body_ctx, w_mm, d_mm, h_mm):
    """Create IfcExtrudedAreaSolid from 2D IfcRectangleProfileDef (millimetres)."""
    origin2d = model.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0))
    pos2d = model.create_entity("IfcAxis2Placement2D", Location=origin2d)
    profile = model.create_entity(
        "IfcRectangleProfileDef",
        ProfileType="AREA",
        Position=pos2d,
        XDim=float(w_mm),
        YDim=float(d_mm),
    )
    origin3d = model.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0))
    pos3d = model.create_entity("IfcAxis2Placement3D", Location=origin3d)
    extrude_dir = model.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0))
    solid = model.create_entity(
        "IfcExtrudedAreaSolid",
        SweptArea=profile,
        Position=pos3d,
        ExtrudedDirection=extrude_dir,
        Depth=float(h_mm),
    )
    shape_rep = model.create_entity(
        "IfcShapeRepresentation",
        ContextOfItems=body_ctx,
        RepresentationIdentifier="Body",
        RepresentationType="SweptSolid",
        Items=[solid],
    )
    return model.create_entity("IfcProductDefinitionShape", Representations=[shape_rep])


def add_polygon_extrusion(model, body_ctx, pts_2d_mm, h_mm):
    """Create IfcExtrudedAreaSolid from 2D IfcArbitraryClosedProfileDef (2D points only!)."""
    ifc_pts = [model.create_entity("IfcCartesianPoint", Coordinates=(float(x), float(y))) for x, y in pts_2d_mm]
    ifc_pts.append(ifc_pts[0])
    polyline = model.create_entity("IfcPolyline", Points=ifc_pts)
    profile = model.create_entity(
        "IfcArbitraryClosedProfileDef",
        ProfileType="AREA",
        OuterCurve=polyline,
    )
    origin3d = model.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0))
    pos3d = model.create_entity("IfcAxis2Placement3D", Location=origin3d)
    extrude_dir = model.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0))
    solid = model.create_entity(
        "IfcExtrudedAreaSolid",
        SweptArea=profile,
        Position=pos3d,
        ExtrudedDirection=extrude_dir,
        Depth=float(h_mm),
    )
    shape_rep = model.create_entity(
        "IfcShapeRepresentation",
        ContextOfItems=body_ctx,
        RepresentationIdentifier="Body",
        RepresentationType="SweptSolid",
        Items=[solid],
    )
    return model.create_entity("IfcProductDefinitionShape", Representations=[shape_rep])


def add_cylinder_representation(model, body_ctx, radius_mm, length_mm):
    """Create IfcExtrudedAreaSolid from 2D IfcCircleProfileDef along local +Z."""
    origin2d = model.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0))
    pos2d = model.create_entity("IfcAxis2Placement2D", Location=origin2d)
    profile = model.create_entity(
        "IfcCircleProfileDef",
        ProfileType="AREA",
        Position=pos2d,
        Radius=float(radius_mm),
    )
    origin3d = model.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0))
    pos3d = model.create_entity("IfcAxis2Placement3D", Location=origin3d)
    extrude_dir = model.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0))
    solid = model.create_entity(
        "IfcExtrudedAreaSolid",
        SweptArea=profile,
        Position=pos3d,
        ExtrudedDirection=extrude_dir,
        Depth=float(length_mm),
    )
    shape_rep = model.create_entity(
        "IfcShapeRepresentation",
        ContextOfItems=body_ctx,
        RepresentationIdentifier="Body",
        RepresentationType="SweptSolid",
        Items=[solid],
    )
    return model.create_entity("IfcProductDefinitionShape", Representations=[shape_rep])


def pipe_matrix_m(axis, x0_mm, x1_mm, y0_mm, y1_mm, z_ctr_mm):
    """4x4 matrix (translation in METRES) orienting local +Z cylinder extrusion along +X or +Y."""
    M = np.eye(4, dtype=float)
    if axis == "X":
        M[:3, 0] = [0.0, 1.0, 0.0]
        M[:3, 1] = [0.0, 0.0, 1.0]
        M[:3, 2] = [1.0, 0.0, 0.0]
        M[0, 3] = x0_mm / 1000.0
        M[1, 3] = ((y0_mm + y1_mm) / 2.0) / 1000.0
        M[2, 3] = z_ctr_mm / 1000.0
        length = x1_mm - x0_mm
    else:
        M[:3, 0] = [1.0, 0.0, 0.0]
        M[:3, 1] = [0.0, 0.0, -1.0]
        M[:3, 2] = [0.0, 1.0, 0.0]
        M[0, 3] = ((x0_mm + x1_mm) / 2.0) / 1000.0
        M[1, 3] = y0_mm / 1000.0
        M[2, 3] = z_ctr_mm / 1000.0
        length = y1_mm - y0_mm
    return M, length


def add_pset(model, element, pset_name, props):
    pset = ifcopenshell.api.run("pset.add_pset", model, product=element, name=pset_name)
    ifcopenshell.api.run("pset.edit_pset", model, pset=pset, properties=props)


# =============================================================================
# 6. DIAGNOSTIC CLEARANCE COMPUTATION
# =============================================================================

def horiz_dist_point_to_box(px, py, x0, x1, y0, y1):
    dx = max(x0 - px, 0.0, px - x1)
    dy = max(y0 - py, 0.0, py - y1)
    return math.hypot(dx, dy)


def box_axis_gaps(a, b):
    dx = max(a[0] - b[1], b[0] - a[1], 0.0)
    dy = max(a[2] - b[3], b[2] - a[3], 0.0)
    dz = max(a[4] - b[5], b[4] - a[5], 0.0)
    return dx, dy, dz


def compute_diagnostics(ceiling_sprinklers, inaisle_sprinklers, tray_segs, busway_segs, chw_segs):
    spr_diag = {}
    for tag, sx, sy, z_def, _z_top in ceiling_sprinklers + inaisle_sprinklers:
        info = {}
        for svc_name, segs in [("Tray", tray_segs), ("Busway", busway_segs), ("CHW", chw_segs)]:
            min_h = 1e9
            min_v_under = None
            for _ax, x0, x1, y0, y1, z0, z1, _nm in segs:
                hd = horiz_dist_point_to_box(sx, sy, x0, x1, y0, y1)
                if hd < min_h:
                    min_h = hd
                if hd < 1e-6 and z1 <= z_def:
                    vc = z_def - z1
                    if min_v_under is None or vc < min_v_under:
                        min_v_under = vc
            info[f"MinHorizClearance_{svc_name}_mm"] = round(min_h, 2)
            info[f"VertClearanceUnderDeflector_{svc_name}_mm"] = (
                round(min_v_under, 2) if min_v_under is not None else -1.0
            )
        spr_diag[tag] = info

    pdu_diag = {}
    for tag, row, tile, x_sw, y_sw, facing in PDUS:
        px0, px1 = x_sw, x_sw + PDU_W
        py0, py1 = y_sw, y_sw + PDU_D
        min_h = 1e9
        in_ded = False
        for _ax, x0, x1, y0, y1, z0, z1, _nm in chw_segs:
            dx = max(px0 - x1, x0 - px1, 0.0)
            dy = max(py0 - y1, y0 - py1, 0.0)
            hd = math.hypot(dx, dy)
            if hd < min_h:
                min_h = hd
            if dx == 0.0 and dy == 0.0 and z1 > PDU_H and z0 < PDU_H + 1800.0:
                in_ded = True
        pdu_diag[tag] = {
            "NearestCHW_HorizClearance_mm": round(min_h, 2),
            "CHW_InDedicatedSpace": in_ded,
            "VertClearanceAbovePDU_CHW_mm": -1.0,
        }

    min_tb_sep = 1e9
    for t in tray_segs:
        ta = t[1:7]
        for b in busway_segs:
            ba = b[1:7]
            dx, dy, dz = box_axis_gaps(ta, ba)
            sep = max(dx, dy, dz)
            if sep < min_tb_sep:
                min_tb_sep = sep

    return spr_diag, pdu_diag, round(min_tb_sep, 2)


# =============================================================================
# 7. MAIN IFC4 BUILDER (DETERMINISTIC)
# =============================================================================

def build_model(out_path):
    global _GUID_SEQ
    _GUID_SEQ = 0
    orig_guid_new = ifcopenshell.guid.new
    ifcopenshell.guid.new = det_guid
    try:
        model = ifcopenshell.api.run("project.create_file", version="IFC4")
        model.header.file_name.time_stamp = "2025-01-01T00:00:00"
        model.header.file_name.name = os.path.basename(out_path)

        project = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcProject", name="DataHall_seed005_d100")
        ifcopenshell.api.run("unit.assign_unit", model, length={"is_metric": True, "raw": "MILLIMETRES"})

        model_ctx = ifcopenshell.api.run("context.add_context", model, context_type="Model")
        body_ctx = ifcopenshell.api.run(
            "context.add_context",
            model,
            context_type="Model",
            context_identifier="Body",
            target_view="MODEL_VIEW",
            parent=model_ctx,
        )

        site = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSite", name="Site")
        building = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuilding", name="DataCenterBuilding")
        storey = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="Level 0")
        storey.Elevation = 0.0
        space = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSpace", name="DataHall")

        ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])
        ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[building])
        ifcopenshell.api.run("aggregate.assign_object", model, relating_object=building, products=[storey])
        ifcopenshell.api.run("aggregate.assign_object", model, relating_object=storey, products=[space])

        all_elements = []

        def place_box_element(ifc_class, name, predefined_type, object_type,
                              xc, yc, z0, w, d, h, rot_z_deg=0.0):
            el = ifcopenshell.api.run(
                "root.create_entity", model, ifc_class=ifc_class,
                name=name, predefined_type=predefined_type,
            )
            if object_type is not None:
                el.ObjectType = object_type
            el.Representation = add_box_representation(model, body_ctx, w, d, h)
            ifcopenshell.api.run(
                "geometry.edit_object_placement", model, product=el,
                matrix=placement_matrix_m(xc, yc, z0, rot_z_deg),
            )
            all_elements.append(el)
            return el

        # --- A. Access Floor (IfcCovering / FLOORING, 35 mm thick panel at z = [-35, 0]) ---
        floor = ifcopenshell.api.run(
            "root.create_entity", model, ifc_class="IfcCovering",
            name="ACCESS-FLOOR", predefined_type="FLOORING",
        )
        floor.ObjectType = "AccessFloor"
        floor.Representation = add_polygon_extrusion(model, body_ctx, HALL_POLYGON_MM, ACCESS_FLOOR_THK)
        ifcopenshell.api.run(
            "geometry.edit_object_placement", model, product=floor,
            matrix=placement_matrix_m(0.0, 0.0, -ACCESS_FLOOR_THK, 0.0),
        )
        add_pset(model, floor, "Pset_DCM_AccessFloor", {
            "PanelThickness_mm": ACCESS_FLOOR_THK,
            "PlenumDepth_mm": abs(Z_SLAB_TOP),
            "TilePitch_mm": 600.0,
            "CeilingHeight_mm": Z_SOFFIT,
            "MinClearHeight_mm": Z_MIN_CLEAR_HEIGHT,
        })
        all_elements.append(floor)

        # --- B. Structural Columns (8 units, 600 x 600 mm, z = [0, 3050]) ---
        for tag, xc, yc in COLUMNS:
            col = place_box_element(
                "IfcColumn", tag, "COLUMN", "StructuralColumn",
                xc, yc, Z_FINISHED_FLOOR, COLUMN_SIZE_MM, COLUMN_SIZE_MM, Z_SOFFIT,
            )
            add_pset(model, col, "Pset_DCM_Column", {
                "Width_mm": COLUMN_SIZE_MM,
                "Depth_mm": COLUMN_SIZE_MM,
                "Height_mm": Z_SOFFIT,
                "CenterX_mm": xc,
                "CenterY_mm": yc,
            })

        # --- C. Racks (94 units) & In-Row CRAHs (12 units) ---
        racks, inrow_crahs, _row_extents = build_rows_equipment()
        assert len(racks) == 94
        assert len(inrow_crahs) == 12

        for rk in racks:
            rot = 0.0 if rk["facing"] == "NORTH" else 180.0
            el = place_box_element(
                "IfcFurniture", rk["tag"], "USERDEFINED", "Rack",
                rk["xc"], rk["yc"], Z_FINISHED_FLOOR, rk["w"], rk["d"], rk["h"], rot,
            )
            add_pset(model, el, "Pset_DCM_Rack", {
                "Row": rk["row"],
                "CabinetType": rk["type"],
                "Tile": rk["tile"],
                "Width_mm": rk["w"],
                "Depth_mm": rk["d"],
                "Height_mm": rk["h"],
                "RU": rk["ru"],
                "Facing": rk["facing"],
                "DesignLoad_kW": 10.0,
            })

        # --- D. CRAH Units (4 Perimeter + 12 In-Row = 16 total) ---
        all_crahs = []
        for tag, tile, x_sw, y_sw, w, d, h, facing, cap, flow, svc in PERIMETER_CRAHS:
            all_crahs.append({
                "tag": tag, "placement": "PERIMETER", "row": "PERIMETER",
                "x0": x_sw, "x1": x_sw + w, "y0": y_sw, "y1": y_sw + d,
                "xc": x_sw + w / 2.0, "yc": y_sw + d / 2.0,
                "w": w, "d": d, "h": h, "facing": facing, "tile": tile,
                "capacity_kw": cap, "airflow_cmh": flow, "service": svc,
            })
        all_crahs.extend(inrow_crahs)

        for c in all_crahs:
            rot = 0.0 if c["facing"] == "NORTH" else 180.0
            el = place_box_element(
                "IfcUnitaryEquipment", c["tag"], "AIRCONDITIONINGUNIT", "CRAH",
                c["xc"], c["yc"], Z_FINISHED_FLOOR, c["w"], c["d"], c["h"], rot,
            )
            add_pset(model, el, "Pset_DCM_CRAH", {
                "Placement": c["placement"],
                "Row": c["row"],
                "Tile": c["tile"],
                "Width_mm": c["w"],
                "Depth_mm": c["d"],
                "Height_mm": c["h"],
                "Capacity_kW": c["capacity_kw"],
                "Airflow_CMH": c["airflow_cmh"],
                "Facing": c["facing"],
                "Service": c["service"],
            })

        # --- E. Build MEP Routes & Diagnostics ---
        ceiling_sprinklers, inaisle_sprinklers = build_sprinkler_lists()
        assert len(ceiling_sprinklers) == 94
        assert len(inaisle_sprinklers) == 10
        tray_segs, busway_segs, chw_segs = build_mep_routes()
        spr_diag, pdu_diag, min_tb_sep = compute_diagnostics(
            ceiling_sprinklers, inaisle_sprinklers, tray_segs, busway_segs, chw_segs
        )

        # --- F. PDUs (4 units) ---
        for tag, row, tile, x_sw, y_sw, facing in PDUS:
            rot = 0.0 if facing == "NORTH" else 180.0
            xc = x_sw + PDU_W / 2.0
            yc = y_sw + PDU_D / 2.0
            el = place_box_element(
                "IfcElectricDistributionBoard", tag, "DISTRIBUTIONBOARD", "PDU",
                xc, yc, Z_FINISHED_FLOOR, PDU_W, PDU_D, PDU_H, rot,
            )
            props = {
                "ServesRow": row,
                "Tile": tile,
                "Width_mm": PDU_W,
                "Depth_mm": PDU_D,
                "Height_mm": PDU_H,
                "Rating_kVA": 225.0,
                "Facing": facing,
                "DedicatedSpaceAbove_mm": 1800.0,
            }
            props.update(pdu_diag[tag])
            add_pset(model, el, "Pset_DCM_PDU", props)

        # --- G. Cold-Aisle Containment CAC-BC (4 Roof Panels + 4 End Doors) ---
        for tag, x0, x1, y0, y1, z0, z1 in CAC_ROOF_PANELS:
            el = place_box_element(
                "IfcPlate", tag, "USERDEFINED", "ContainmentRoof",
                (x0 + x1) / 2.0, (y0 + y1) / 2.0, z0, x1 - x0, y1 - y0, z1 - z0,
            )
            add_pset(model, el, "Pset_DCM_Containment", {
                "SystemTag": "CAC-BC",
                "Aisle": "B/C",
                "ElementRole": "RoofPanel",
                "RoofWidth_mm": y1 - y0,
                "Thickness_mm": z1 - z0,
                "UndersideElevation_mm": z0,
            })

        for tag, x0, x1, y0, y1, z0, z1 in CAC_END_DOORS:
            el = place_box_element(
                "IfcDoor", tag, "DOOR", "ContainmentDoor",
                (x0 + x1) / 2.0, (y0 + y1) / 2.0, z0, x1 - x0, y1 - y0, z1 - z0,
            )
            add_pset(model, el, "Pset_DCM_Containment", {
                "SystemTag": "CAC-BC",
                "Aisle": "B/C",
                "ElementRole": "EndDoor",
                "Thickness_mm": x1 - x0,
                "OpeningWidth_mm": y1 - y0,
                "Height_mm": z1 - z0,
            })

        # --- H. Sprinklers (94 Ceiling + 10 In-Aisle = 104 total) ---
        spr_r = 25.0
        for mount, lst in [("CEILING", ceiling_sprinklers), ("IN_AISLE", inaisle_sprinklers)]:
            obj_type = "CeilingSprinkler" if mount == "CEILING" else "InAisleSprinkler"
            for tag, sx, sy, z_def, z_top in lst:
                el = ifcopenshell.api.run(
                    "root.create_entity", model, ifc_class="IfcFireSuppressionTerminal",
                    name=tag, predefined_type="SPRINKLER",
                )
                el.ObjectType = obj_type
                el.Representation = add_cylinder_representation(model, body_ctx, spr_r, z_top - z_def)
                ifcopenshell.api.run(
                    "geometry.edit_object_placement", model, product=el,
                    matrix=placement_matrix_m(sx, sy, z_def, 0.0),
                )
                props = {
                    "MountType": mount,
                    "CenterX_mm": sx,
                    "CenterY_mm": sy,
                    "DeflectorElevation_mm": z_def,
                    "StandoffRequired_mm": SPRINKLER_STANDOFF,
                }
                props.update(spr_diag[tag])
                add_pset(model, el, "Pset_DCM_Sprinkler", props)
                all_elements.append(el)

        # --- I. Overhead MEP Services (CT-1, BW-1, CHW-1) ---
        tray_len = 0.0
        for axis, x0, x1, y0, y1, z0, z1, name in tray_segs:
            seg_len = (x1 - x0) if axis == "X" else (y1 - y0)
            tray_len += seg_len
            el = place_box_element(
                "IfcCableCarrierSegment", name, "CABLETRAYSEGMENT", "CableTray",
                (x0 + x1) / 2.0, (y0 + y1) / 2.0, z0, x1 - x0, y1 - y0, z1 - z0,
            )
            add_pset(model, el, "Pset_DCM_Tray", {
                "Service": "Telecom",
                "PathwayTag": "CT-1",
                "Axis": axis,
                "Width_mm": TRAY_W,
                "Height_mm": TRAY_H,
                "Length_mm": round(seg_len, 2),
                "BottomElevation_mm": z0,
                "TopElevation_mm": z1,
                "Zone": "OVERHEAD",
                "Tier": "UPPER",
                "MinSeparationToBusway_mm": min_tb_sep,
            })

        busway_len = 0.0
        for axis, x0, x1, y0, y1, z0, z1, name in busway_segs:
            seg_len = (x1 - x0) if axis == "X" else (y1 - y0)
            busway_len += seg_len
            el = place_box_element(
                "IfcCableSegment", name, "BUSBARSEGMENT", "Busway",
                (x0 + x1) / 2.0, (y0 + y1) / 2.0, z0, x1 - x0, y1 - y0, z1 - z0,
            )
            add_pset(model, el, "Pset_DCM_Busway", {
                "Service": "Power",
                "PathwayTag": "BW-1",
                "Axis": axis,
                "Width_mm": BUSWAY_W,
                "Height_mm": BUSWAY_H,
                "Length_mm": round(seg_len, 2),
                "BottomElevation_mm": z0,
                "TopElevation_mm": z1,
                "Zone": "OVERHEAD",
                "Tier": "MIDDLE",
                "MaxSupportSpacing_mm": 1400.0,
                "MinSeparationToTray_mm": min_tb_sep,
            })

        chw_len = 0.0
        for axis, x0, x1, y0, y1, z0, z1, name in chw_segs:
            M, seg_len = pipe_matrix_m(axis, x0, x1, y0, y1, (z0 + z1) / 2.0)
            chw_len += seg_len
            el = ifcopenshell.api.run(
                "root.create_entity", model, ifc_class="IfcPipeSegment",
                name=name, predefined_type="RIGIDSEGMENT",
            )
            el.ObjectType = "ChilledWaterPipe"
            el.Representation = add_cylinder_representation(model, body_ctx, CHW_EFF_R, seg_len)
            ifcopenshell.api.run("geometry.edit_object_placement", model, product=el, matrix=M)
            add_pset(model, el, "Pset_DCM_Pipe", {
                "Service": "ChilledWater",
                "PathwayTag": "CHW-1",
                "Axis": axis,
                "NominalDiameter_mm": 100.0,
                "PipeOD_mm": CHW_PIPE_OD,
                "InsulationThickness_mm": CHW_INSUL_THK,
                "EffectiveOD_mm": CHW_EFF_OD,
                "Length_mm": round(seg_len, 2),
                "CenterElevation_mm": round((z0 + z1) / 2.0, 2),
                "BottomElevation_mm": round(z0, 2),
                "TopElevation_mm": round(z1, 2),
                "Zone": "OVERHEAD",
                "Tier": "LOWER",
            })
            all_elements.append(el)

        # --- J. Diagnostic Busway Hangers (<= 1400 mm spacing, NEC 368.30 <= 1500 mm) ---
        for tag, x0, x1, y0, y1, z0, z1, parent_seg in build_busway_hangers(busway_segs):
            el = place_box_element(
                "IfcBuildingElementProxy", tag, "ELEMENT", "BuswayHanger",
                (x0 + x1) / 2.0, (y0 + y1) / 2.0, z0, x1 - x0, y1 - y0, z1 - z0,
            )
            add_pset(model, el, "Pset_DCM_Support", {
                "Service": "Power",
                "SupportedElement": parent_seg,
                "MaxSpacing_mm": 1400.0,
                "CodeReference": "NFPA 70 Article 368.30 (1500 mm max)",
            })

        # --- K. Diagnostic Service Drops / Taps / Terminations ---
        for tag, obj_type, svc, target, x0, x1, y0, y1, z0, z1 in build_service_taps(all_crahs):
            el = place_box_element(
                "IfcBuildingElementProxy", tag, "ELEMENT", obj_type,
                (x0 + x1) / 2.0, (y0 + y1) / 2.0, z0, x1 - x0, y1 - y0, z1 - z0,
            )
            add_pset(model, el, "Pset_DCM_Drop", {
                "Service": svc,
                "ServedTarget": target,
                "BottomElevation_mm": round(z0, 2),
            })

        # --- L. Assign all elements to Level 0 Storey & record hall summary Pset on Space ---
        ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey, products=all_elements)

        add_pset(model, space, "Pset_DCM_HallSummary", {
            "HallID": "hall_seed005_d100",
            "RackCount": len(racks),
            "CRAHCount": len(all_crahs),
            "PDUCount": len(PDUS),
            "ColumnCount": len(COLUMNS),
            "SprinklerCount": len(ceiling_sprinklers) + len(inaisle_sprinklers),
            "Tray_OverheadLength_mm": round(tray_len, 2),
            "Tray_UnderfloorLength_mm": 0.0,
            "Busway_OverheadLength_mm": round(busway_len, 2),
            "Busway_UnderfloorLength_mm": 0.0,
            "CHW_OverheadLength_mm": round(chw_len, 2),
            "CHW_UnderfloorLength_mm": 0.0,
            "MinTrayBuswaySeparation_mm": min_tb_sep,
        })

        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        model.write(out_path)
        return model
    finally:
        ifcopenshell.guid.new = orig_guid_new


if __name__ == "__main__":
    out_file = sys.argv[1] if len(sys.argv) > 1 else os.path.join("output", "model.ifc")
    build_model(out_file)
    print(f"Wrote {out_file}")
