"""Coordinated IFC4 BIM model for Data Hall 1 (hall_seed000_d000).

Rebuilds the architectural/structural/MEP/FP coordination background from sheets
A-101, A-301, A-601, A-602, M-101, E-101, and F-101, and routes three clash-free,
code-compliant, connected MEP networks (telecom cable tray, power busway, chilled
water pipe) from the West-wall service entries at (0, 9900) mm.

Usage:
    python3 output/solution.py [output_ifc_path]
"""
import math
import os
import sys
import numpy as np
import ifcopenshell
import ifcopenshell.api


DEFAULT_OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model.ifc")
OUT_PATH = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OUT


# =============================================================================
# HALL & SCHEDULE LITERALS (reconciled from A-101, A-301, A-601, A-602,
# M-101, E-101, F-101)
# =============================================================================

HALL_X = 27000.0           # mm, 45 tiles x 600 mm (A..AS), A-101
HALL_Y = 21000.0           # mm, 35 tiles x 600 mm (01..35), A-101
TILE_PITCH = 600.0         # mm, A-101 / A-602

Z_SLAB_TOP = -900.0        # mm, top of structural slab, A-301 / A-602
Z_FLOOR_BOT = -35.0        # mm, underside of 35 mm access floor panel, A-301 / A-602
Z_FFL = 0.0                # mm, finished floor level, A-301 / A-602
Z_MIN_CLEAR = 2600.0       # mm, minimum clear height, A-301 / A-602
Z_CEIL_SPRINKLER = 3346.0  # mm, ceiling sprinkler deflector (3600 - 254), A-301 / F-101
Z_SOFFIT = 3600.0          # mm, ceiling slab soffit, A-301 / A-602
Z_AISLE_SPRINKLER = 1890.0 # mm, sub-containment deflector, A-301 Detail 3 / F-101

CAB_DEPTH = 1200.0         # mm, A-601
CAB_HEIGHT = 2000.0        # mm, A-601
CAB_WIDTHS = {"C1": 600.0, "N1": 800.0}  # mm, A-601 Cabinet Type Schedule
CAB_POWER_KW = 8.0         # kW, A-601
CAB_LOAD_KG = 1363.0       # kg, A-601
CAB_RU = 42                # U, A-601

# 6 structural columns, 600 x 600 mm, full height -900..+3600 mm (A-101, A-301)
COLUMNS = [
    ("COL-A1", 8400.0,  8400.0),
    ("COL-B1", 16800.0, 8400.0),
    ("COL-C1", 25200.0, 8400.0),
    ("COL-A2", 8400.0,  16800.0),
    ("COL-B2", 16800.0, 16800.0),
    ("COL-C2", 25200.0, 16800.0),
]
COL_SIZE = 600.0

# Cabinet rows A..F (A-101, A-601, verified against M-101 & E-101)
# West section starts at West edge of tile D (X = 1800 mm);
# East section starts after central cross-aisle CA at X = 11400 mm (tile S).
ROW_SPECS = [
    {
        "row": "A", "y": 3000.0, "facing": "SOUTH", "first_tile": "D05", "last_tile": "AF05",
        "west": ["4C1", "CU", "3C1", "N1", "3C1", "CU"],
        "east": ["6C1", "SP", "CU", "5C1"],
    },
    {
        "row": "B", "y": 6000.0, "facing": "NORTH", "first_tile": "D10", "last_tile": "AG10",
        "west": ["4C1", "CU", "5C1", "2N1", "CU"],
        "east": ["7C1", "SP", "CU", "5C1"],
    },
    {
        "row": "C", "y": 8400.0, "facing": "SOUTH", "first_tile": "D14", "last_tile": "AF14",
        "west": ["3C1", "CU", "6C1", "2-600", "CU"],
        "east": ["N1", "4C1", "CU", "SP", "C1", "2-600", "3C1"],
    },
    {
        "row": "D", "y": 11400.0, "facing": "NORTH", "first_tile": "D19", "last_tile": "AG19",
        "west": ["4C1", "CU", "3C1", "2N1", "2C1", "CU"],
        "east": ["7C1", "SP", "CU", "5C1"],
    },
    {
        "row": "E", "y": 13800.0, "facing": "SOUTH", "first_tile": "D23", "last_tile": "AF23",
        "west": ["4C1", "CU", "5C1", "N1", "C1", "CU"],
        "east": ["6C1", "SP", "CU", "5C1"],
    },
    {
        "row": "F", "y": 16800.0, "facing": "NORTH", "first_tile": "D28", "last_tile": "AG28",
        "west": ["4C1", "CU", "5C1", "2-600", "CU"],
        "east": ["2N1", "5C1", "2-600", "CU", "4C1"],
    },
]

# 4 Perimeter CRAHs along South wall (Y = 0..900 mm, facing NORTH, A-601 & M-101)
PERIM_CRAHS = [
    ("CRAH-01", "B01",  600.0,   0.0),
    ("CRAH-02", "P01",  9000.0,  0.0),
    ("CRAH-03", "AC01", 16800.0, 0.0),
    ("CRAH-04", "AQ01", 25200.0, 0.0),
]
PERIM_CRAH_W = 1200.0
PERIM_CRAH_D = 900.0
PERIM_CRAH_H = 2000.0

INROW_CRAH_W = 600.0
INROW_CRAH_D = 1200.0
INROW_CRAH_H = 2000.0

# 6 PDUs (762 x 813 x 1956 mm, 225 kVA, 1800 mm east of each row end, A-601 & E-101)
PDU_W = 762.0
PDU_D = 813.0
PDU_H = 1956.0
PDUS = [
    # (name, row, tile, x_min, y_min, facing)
    ("PDU-01", "A", "AJ05", 21000.0, 2400.0,          "SOUTH"),
    ("PDU-02", "B", "AK10", 21600.0, 6600.0 - PDU_D,  "NORTH"),
    ("PDU-03", "C", "AJ14", 21200.0, 7800.0,          "SOUTH"),
    ("PDU-04", "D", "AK19", 21600.0, 12000.0 - PDU_D, "NORTH"),
    ("PDU-05", "E", "AJ23", 21000.0, 13200.0,         "SOUTH"),
    ("PDU-06", "F", "AK28", 22000.0, 17400.0 - PDU_D, "NORTH"),
]

# Cold Aisle Containment (A-602, A-101, A-301):
# 2 roof panels per contained aisle (X = 1800..10200 and 11400..19800), W = 1400 mm,
# Z = 2000..2055.5 mm; 4 end doors per aisle (60 mm thick x 1400 mm wide x 2055.5 mm high)
# abutting each roof panel end outside the cabinet/panel extents.
CONTAINMENT_AISLES = [
    ("CAC-BC", 7200.0),
    ("CAC-DE", 12600.0),
]
CAC_ROOF_PANELS_X = [
    ("W", 1800.0,  10200.0),
    ("E", 11400.0, 19800.0),
]
CAC_DOOR_SPANS_X = [
    ("W1", 1740.0,  1800.0),
    ("W2", 10200.0, 10260.0),
    ("E1", 11340.0, 11400.0),
    ("E2", 19800.0, 19860.0),
]
CAC_ROOF_W = 1400.0
CAC_ROOF_Z0 = 2000.0
CAC_ROOF_THK = 55.5
CAC_DOOR_THK = 60.0
CAC_DOOR_H = 2055.5

# Sprinkler heads (F-101 & A-301):
# 63 ceiling heads (9 x 7 grid @ 3000 mm, 1500 mm from walls, deflector Z = +3346 mm).
# Per F-101 Detail 2 (1500 mm column keep-out, head relocated clear), the two grid points
# falling on the corners of COL-B2 (16800, 16800) and COL-C2 (25200, 16800) are relocated
# outside the 1500 mm keep-out box (+/- 750 mm from column centre) while remaining well
# within NFPA 13 max spacing (<= 4600 mm) and max wall distance (<= 2300 mm).
CEIL_SP_XS = [1500.0 + 3000.0 * i for i in range(9)]
CEIL_SP_YS = [1500.0 + 3000.0 * j for j in range(7)]
CEIL_SP_RELOCATIONS = {
    (16500.0, 16500.0): (16000.0, 16500.0),  # clear of COL-B2 1500 mm keep-out
    (25500.0, 16500.0): (25500.0, 16000.0),  # clear of COL-C2 1500 mm keep-out
}

# 16 in-aisle sub-containment heads (8 per contained aisle, 4 per 8400 mm panel, Z = +1890 mm)
AISLE_SP_XS = [
    1800.0 + 500.0 + i * (7400.0 / 3.0) for i in range(4)
] + [
    11400.0 + 500.0 + i * (7400.0 / 3.0) for i in range(4)
]
SP_HEAD_RADIUS = 25.0

# MEP pathway section dimensions (A-602 Table 2 & Notes 1, 4)
TRAY_W = 683.0
TRAY_H = 127.0
BUS_W = 128.0
BUS_H = 147.0
CHW_BARE_OD = 114.3
CHW_INSUL = 25.4
CHW_OD = CHW_BARE_OD + 2.0 * CHW_INSUL  # 165.1 mm insulated OD
CHW_R = CHW_OD / 2.0                    # 82.55 mm

# Service entry (M-101, E-101): West wall X = 0, Y = 9900 mm
ENTRY_X = 0.0
ENTRY_Y = 9900.0

# Fixed tier elevations (unambiguous relative to FFL = 0 mm):
# - Telecom Cable Tray: Overhead, Z = [2740.0, 2867.0] (Z_c = +2803.5 mm)
#   (+140 mm above 2600 headroom, +479 mm clear below 3346 ceiling sprinkler deflectors)
# - Power Busway: Under-floor, Z = [-300.0, -153.0] (Z_c = -226.5 mm)
#   (+118 mm below -35 floor panel, +600 mm above -900 slab, 2893 mm vertical gap to tray)
# - Chilled Water Pipe: Under-floor, Z = [-700.0, -534.9] (Z_c = -617.45 mm)
#   (+234.9 mm below busway, +200 mm above -900 slab, completely clear of PDU dedicated space)
TRAY_Z0 = 2740.0
TRAY_ZC = TRAY_Z0 + TRAY_H / 2.0
BUS_Z0 = -300.0
BUS_ZC = BUS_Z0 + BUS_H / 2.0
CHW_Z0 = -700.0
CHW_ZC = CHW_Z0 + CHW_R

# Comb spine and corridor Y coordinates
TRUNK_X = 1800.0
Y_AB = 4500.0     # Hot aisle between Row A (3000) and Row B (6000)
Y_CD = 9900.0     # Hot aisle between Row C (8400) and Row D (11400) == ENTRY_Y
Y_EF = 15300.0    # Hot aisle between Row E (13800) and Row F (16800)
Y_PERIM = 1400.0  # South perimeter CRAH header (950 mm north of CRAH-01..04 centers at Y=450)

# Branch East end X coordinates (>= 83.9% X-span & >= 82.6% strict cabinet count for every row,
# and directly serving all 18 in-row CRAHs and all 4 perimeter CRAHs within 2500 mm)
X_END_AB = 16900.0
X_END_CD = 16900.0
X_END_EF = 17900.0
X_END_PERIM = 24600.0


# =============================================================================
# DETERMINISTIC GUID & IFC GEOMETRY HELPERS
# =============================================================================

def deterministic_guid(index):
    """Deterministic valid 22-char IFC base64 GUID for a given integer index."""
    hex_str = f"dc000000000040008000{index:012x}"
    return ifcopenshell.guid.compress(hex_str)


def make_placement_matrix(cx_mm, cy_mm, cz_mm, yaw_rad=0.0):
    """4x4 homogeneous matrix with translation in METRES (per ifcopenshell.api contract)."""
    c = math.cos(yaw_rad)
    s = math.sin(yaw_rad)
    return np.array([
        [c, -s, 0.0, cx_mm / 1000.0],
        [s,  c, 0.0, cy_mm / 1000.0],
        [0.0, 0.0, 1.0, cz_mm / 1000.0],
        [0.0, 0.0, 0.0, 1.0],
    ], dtype=float)


def facing_yaw(facing):
    """Rotation about Z (rad) about footprint centre: NORTH (+Y) = 0, SOUTH (-Y) = pi."""
    return 0.0 if facing == "NORTH" else math.pi


def add_pset(f, element, pset_name, props):
    """Attach an IfcPropertySet."""
    pset = ifcopenshell.api.run("pset.add_pset", f, product=element, name=pset_name)
    ifcopenshell.api.run("pset.edit_pset", f, pset=pset, properties=props)
    return pset


def make_rect_box_rep(f, body_ctx, w_mm, d_mm, h_mm):
    """Centered 2D rectangle profile [-w/2, w/2] x [-d/2, d/2] extruded +Z by h_mm (all mm)."""
    pt2d = f.createIfcCartesianPoint((0.0, 0.0))
    pos2d = f.createIfcAxis2Placement2D(pt2d)
    prof = f.createIfcRectangleProfileDef("AREA", None, pos2d, float(w_mm), float(d_mm))
    pos3d = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0)))
    dir_z = f.createIfcDirection((0.0, 0.0, 1.0))
    solid = f.createIfcExtrudedAreaSolid(prof, pos3d, dir_z, float(h_mm))
    rep = f.createIfcShapeRepresentation(body_ctx, "Body", "SweptSolid", [solid])
    return f.createIfcProductDefinitionShape(None, None, [rep])


def make_cylinder_rep(f, body_ctx, radius_mm, length_mm, axis="Z"):
    """Circular 2D profile extruded along local +X, +Y, or +Z from origin (all mm)."""
    pt2d = f.createIfcCartesianPoint((0.0, 0.0))
    pos2d = f.createIfcAxis2Placement2D(pt2d)
    prof = f.createIfcCircleProfileDef("AREA", None, pos2d, float(radius_mm))
    if axis == "Z":
        pos3d = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0)))
    elif axis == "X":
        pos3d = f.createIfcAxis2Placement3D(
            f.createIfcCartesianPoint((0.0, 0.0, 0.0)),
            f.createIfcDirection((1.0, 0.0, 0.0)),
            f.createIfcDirection((0.0, 1.0, 0.0)),
        )
    elif axis == "Y":
        pos3d = f.createIfcAxis2Placement3D(
            f.createIfcCartesianPoint((0.0, 0.0, 0.0)),
            f.createIfcDirection((0.0, 1.0, 0.0)),
            f.createIfcDirection((-1.0, 0.0, 0.0)),
        )
    else:
        raise ValueError(f"Unsupported axis {axis}")
    dir_ext = f.createIfcDirection((0.0, 0.0, 1.0))
    solid = f.createIfcExtrudedAreaSolid(prof, pos3d, dir_ext, float(length_mm))
    rep = f.createIfcShapeRepresentation(body_ctx, "Body", "SweptSolid", [solid])
    return f.createIfcProductDefinitionShape(None, None, [rep])


def make_rect_loop_2d(f, x0, y0, x1, y1):
    """Closed 2D IfcPolyline rectangle (strictly 2D points)."""
    pts = [
        f.createIfcCartesianPoint((float(x0), float(y0))),
        f.createIfcCartesianPoint((float(x1), float(y0))),
        f.createIfcCartesianPoint((float(x1), float(y1))),
        f.createIfcCartesianPoint((float(x0), float(y1))),
    ]
    pts.append(pts[0])
    return f.createIfcPolyline(pts)


def make_floor_with_voids_rep(f, body_ctx, hall_x, hall_y, thickness_mm, void_rects):
    """Access floor extrusion with 2D rectangular cutouts for structural columns."""
    outer = make_rect_loop_2d(f, 0.0, 0.0, hall_x, hall_y)
    inners = [make_rect_loop_2d(f, x0, y0, x1, y1) for (x0, y0, x1, y1) in void_rects]
    prof = f.createIfcArbitraryProfileDefWithVoids("AREA", None, outer, inners)
    pos3d = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0)))
    dir_z = f.createIfcDirection((0.0, 0.0, 1.0))
    solid = f.createIfcExtrudedAreaSolid(prof, pos3d, dir_z, float(thickness_mm))
    rep = f.createIfcShapeRepresentation(body_ctx, "Body", "SweptSolid", [solid])
    return f.createIfcProductDefinitionShape(None, None, [rep])


def create_element(f, storey, ifc_class, name, predefined_type=None, object_type=None):
    """Create IFC4 element and assign to storey."""
    kwargs = {"ifc_class": ifc_class, "name": name}
    if predefined_type is not None:
        kwargs["predefined_type"] = predefined_type
    el = ifcopenshell.api.run("root.create_entity", f, **kwargs)
    if object_type is not None:
        el.ObjectType = object_type
    ifcopenshell.api.run("spatial.assign_container", f, products=[el], relating_structure=storey)
    return el


def parse_bay_token(tok):
    """Expand bay sequence token into list of (kind, width_mm)."""
    if tok == "2-600":
        return [("GAP", 1200.0)]
    if tok == "SP":
        return [("SP", 600.0)]
    if tok == "CU":
        return [("CU", INROW_CRAH_W)]
    if tok.endswith("C1"):
        n = int(tok[:-2]) if tok[:-2] else 1
        return [("C1", CAB_WIDTHS["C1"])] * n
    if tok.endswith("N1"):
        n = int(tok[:-2]) if tok[:-2] else 1
        return [("N1", CAB_WIDTHS["N1"])] * n
    raise ValueError(f"Unknown bay token: {tok}")


def place_axis_box_segment(f, storey, body_ctx, ifc_class, predefined_type, name,
                           x0, y0, z0, x1, y1, z1, object_type=None):
    """Place an axis-aligned rectangular MEP segment spanning [x0,x1] x [y0,y1] x [z0,z1] (mm)."""
    w = x1 - x0
    d = y1 - y0
    h = z1 - z0
    cx = (x0 + x1) / 2.0
    cy = (y0 + y1) / 2.0
    el = create_element(f, storey, ifc_class, name, predefined_type, object_type)
    el.Representation = make_rect_box_rep(f, body_ctx, w, d, h)
    ifcopenshell.api.run(
        "geometry.edit_object_placement", f, product=el,
        matrix=make_placement_matrix(cx, cy, z0, 0.0),
    )
    return el


def place_pipe_segment(f, storey, body_ctx, name, p0, p1, radius_mm):
    """Place an axis-aligned cylindrical IfcPipeSegment from p0=(x0,y0,z0) to p1=(x1,y1,z1) (mm)."""
    x0, y0, z0 = p0
    x1, y1, z1 = p1
    dx, dy, dz = x1 - x0, y1 - y0, z1 - z0
    if abs(dx) > 1e-6 and abs(dy) < 1e-6 and abs(dz) < 1e-6:
        axis = "X"
        length = abs(dx)
        sx, sy, sz = min(x0, x1), y0, z0
    elif abs(dy) > 1e-6 and abs(dx) < 1e-6 and abs(dz) < 1e-6:
        axis = "Y"
        length = abs(dy)
        sx, sy, sz = x0, min(y0, y1), z0
    elif abs(dz) > 1e-6 and abs(dx) < 1e-6 and abs(dy) < 1e-6:
        axis = "Z"
        length = abs(dz)
        sx, sy, sz = x0, y0, min(z0, z1)
    else:
        raise ValueError(f"Pipe segment must be axis-aligned: {p0} -> {p1}")

    el = create_element(f, storey, "IfcPipeSegment", name, predefined_type="RIGIDSEGMENT")
    el.Representation = make_cylinder_rep(f, body_ctx, radius_mm, length, axis=axis)
    ifcopenshell.api.run(
        "geometry.edit_object_placement", f, product=el,
        matrix=make_placement_matrix(sx, sy, sz, 0.0),
    )
    return el


def normalize_deterministic(f, out_path):
    """Ensure byte-for-byte deterministic GUIDs, set ordering, and header metadata."""
    roots = sorted(f.by_type("IfcRoot"), key=lambda e: e.id())
    for idx, ent in enumerate(roots, start=1):
        ent.GlobalId = deterministic_guid(idx)
    for rel in f.by_type("IfcRelContainedInSpatialStructure"):
        rel.RelatedElements = tuple(sorted(rel.RelatedElements, key=lambda e: e.id()))
    for rel in f.by_type("IfcRelAggregates"):
        rel.RelatedObjects = tuple(sorted(rel.RelatedObjects, key=lambda e: e.id()))
    for ua in f.by_type("IfcUnitAssignment"):
        ua.Units = tuple(sorted(ua.Units, key=lambda e: e.id()))
    f.header.file_name.name = os.path.basename(out_path)
    f.header.file_name.time_stamp = "2026-01-01T00:00:00+00:00"


# =============================================================================
# BUILD MODEL
# =============================================================================

def build_model(out_path):
    f = ifcopenshell.api.run("project.create_file", version="IFC4")

    # Project & Spatial Structure (millimetre units)
    project = ifcopenshell.api.run(
        "root.create_entity", f, ifc_class="IfcProject", name="Data Hall 1 - hall_seed000_d000",
    )

    u_len = ifcopenshell.api.run("unit.add_si_unit", f, unit_type="LENGTHUNIT", prefix="MILLI")
    u_area = ifcopenshell.api.run("unit.add_si_unit", f, unit_type="AREAUNIT")
    u_vol = ifcopenshell.api.run("unit.add_si_unit", f, unit_type="VOLUMEUNIT")
    u_ang = ifcopenshell.api.run("unit.add_si_unit", f, unit_type="PLANEANGLEUNIT")
    ifcopenshell.api.run("unit.assign_unit", f, units=[u_len, u_area, u_vol, u_ang])

    ctx = ifcopenshell.api.run("context.add_context", f, context_type="Model")
    body_ctx = ifcopenshell.api.run(
        "context.add_context", f, context_type="Model",
        context_identifier="Body", target_view="MODEL_VIEW", parent=ctx,
    )

    site = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcSite", name="Data Center Campus")
    building = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuilding", name="Data Hall Building")
    storey = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="Data Hall 1")
    storey.Elevation = 0.0

    ifcopenshell.api.run("aggregate.assign_object", f, products=[site], relating_object=project)
    ifcopenshell.api.run("aggregate.assign_object", f, products=[building], relating_object=site)
    ifcopenshell.api.run("aggregate.assign_object", f, products=[storey], relating_object=building)

    add_pset(f, storey, "Pset_DCM_DataHall", {
        "HallId": "hall_seed000_d000",
        "HallWidthX_mm": HALL_X,
        "HallDepthY_mm": HALL_Y,
        "TilePitch_mm": TILE_PITCH,
        "FinishedFloorElevation_mm": Z_FFL,
        "AccessFloorThickness_mm": abs(Z_FLOOR_BOT),
        "StructuralSlabElevation_mm": Z_SLAB_TOP,
        "CeilingSoffitElevation_mm": Z_SOFFIT,
        "MinClearHeight_mm": Z_MIN_CLEAR,
        "CeilingSprinklerDeflector_mm": Z_CEIL_SPRINKLER,
        "InAisleSprinklerDeflector_mm": Z_AISLE_SPRINKLER,
    })

    # -------------------------------------------------------------------------
    # 1. ACCESS FLOOR (IfcCovering / FLOORING, Z = -35..0 mm, with column voids)
    # -------------------------------------------------------------------------
    col_voids = [
        (cx - COL_SIZE / 2.0, cy - COL_SIZE / 2.0, cx + COL_SIZE / 2.0, cy + COL_SIZE / 2.0)
        for (_, cx, cy) in COLUMNS
    ]
    floor = create_element(f, storey, "IfcCovering", "ACCESS-FLOOR-01", predefined_type="FLOORING")
    floor.Representation = make_floor_with_voids_rep(f, body_ctx, HALL_X, HALL_Y, 35.0, col_voids)
    ifcopenshell.api.run(
        "geometry.edit_object_placement", f, product=floor,
        matrix=make_placement_matrix(0.0, 0.0, Z_FLOOR_BOT, 0.0),
    )
    add_pset(f, floor, "Pset_DCM_AccessFloor", {
        "FinishedFloorElevation_mm": Z_FFL,
        "PanelThickness_mm": 35.0,
        "StructuralSlabElevation_mm": Z_SLAB_TOP,
        "PlenumClearHeight_mm": abs(Z_SLAB_TOP) - 35.0,
        "TilePitch_mm": TILE_PITCH,
    })

    # -------------------------------------------------------------------------
    # 2. STRUCTURAL COLUMNS (6 x IfcColumn / COLUMN, 600x600, Z = -900..+3600)
    # -------------------------------------------------------------------------
    col_h = Z_SOFFIT - Z_SLAB_TOP  # 4500 mm
    for col_name, cx, cy in COLUMNS:
        col = create_element(f, storey, "IfcColumn", col_name, predefined_type="COLUMN")
        col.Representation = make_rect_box_rep(f, body_ctx, COL_SIZE, COL_SIZE, col_h)
        ifcopenshell.api.run(
            "geometry.edit_object_placement", f, product=col,
            matrix=make_placement_matrix(cx, cy, Z_SLAB_TOP, 0.0),
        )
        add_pset(f, col, "Pset_DCM_Column", {
            "GridRef": col_name.replace("COL-", ""),
            "Width_mm": COL_SIZE,
            "Depth_mm": COL_SIZE,
            "BottomElevation_mm": Z_SLAB_TOP,
            "TopElevation_mm": Z_SOFFIT,
        })

    # -------------------------------------------------------------------------
    # 3. CABINETS (128 x IfcFurniture / USERDEFINED / "Rack") &
    #    IN-ROW CRAHs (18 x IfcUnitaryEquipment / AIRHANDLER)
    # -------------------------------------------------------------------------
    for spec in ROW_SPECS:
        row_id = spec["row"]
        y_row = spec["y"]
        facing = spec["facing"]
        yaw = facing_yaw(facing)
        rack_idx = 0
        crah_idx = 0

        for start_x, tokens in [(1800.0, spec["west"]), (11400.0, spec["east"])]:
            x = start_x
            for tok in tokens:
                for kind, w in parse_bay_token(tok):
                    cx = x + w / 2.0
                    if kind in ("C1", "N1"):
                        rack_idx += 1
                        rname = f"RACK-{row_id}{rack_idx:02d}"
                        rack = create_element(
                            f, storey, "IfcFurniture", rname,
                            predefined_type="USERDEFINED", object_type="Rack",
                        )
                        rack.Representation = make_rect_box_rep(f, body_ctx, w, CAB_DEPTH, CAB_HEIGHT)
                        ifcopenshell.api.run(
                            "geometry.edit_object_placement", f, product=rack,
                            matrix=make_placement_matrix(cx, y_row, Z_FFL, yaw),
                        )
                        add_pset(f, rack, "Pset_DCM_Rack", {
                            "Row": row_id,
                            "CabinetType": kind,
                            "RackUnits": CAB_RU,
                            "Width_mm": w,
                            "Depth_mm": CAB_DEPTH,
                            "Height_mm": CAB_HEIGHT,
                            "FrontFacing": facing,
                            "DesignPower_kW": CAB_POWER_KW,
                            "MaxLoad_kg": CAB_LOAD_KG,
                        })
                    elif kind == "CU":
                        crah_idx += 1
                        cname = f"CRAH-{row_id}-{crah_idx:02d}"
                        crah = create_element(
                            f, storey, "IfcUnitaryEquipment", cname,
                            predefined_type="AIRHANDLER",
                        )
                        crah.Representation = make_rect_box_rep(
                            f, body_ctx, INROW_CRAH_W, INROW_CRAH_D, INROW_CRAH_H,
                        )
                        ifcopenshell.api.run(
                            "geometry.edit_object_placement", f, product=crah,
                            matrix=make_placement_matrix(cx, y_row, Z_FFL, yaw),
                        )
                        add_pset(f, crah, "Pset_DCM_CRAH", {
                            "Location": "In-Row",
                            "Row": row_id,
                            "Width_mm": INROW_CRAH_W,
                            "Depth_mm": INROW_CRAH_D,
                            "Height_mm": INROW_CRAH_H,
                            "Capacity_kW": 50.0,
                            "Airflow_m3h": 9000.0,
                            "FrontFacing": facing,
                            "PipeSize": "DN50",
                        })
                    x += w

    # -------------------------------------------------------------------------
    # 4. PERIMETER CRAHs (4 x IfcUnitaryEquipment / AIRHANDLER)
    # -------------------------------------------------------------------------
    for cname, tile, x_min, y_min in PERIM_CRAHS:
        cx = x_min + PERIM_CRAH_W / 2.0
        cy = y_min + PERIM_CRAH_D / 2.0
        crah = create_element(
            f, storey, "IfcUnitaryEquipment", cname,
            predefined_type="AIRHANDLER",
        )
        crah.Representation = make_rect_box_rep(
            f, body_ctx, PERIM_CRAH_W, PERIM_CRAH_D, PERIM_CRAH_H,
        )
        ifcopenshell.api.run(
            "geometry.edit_object_placement", f, product=crah,
            matrix=make_placement_matrix(cx, cy, Z_FFL, facing_yaw("NORTH")),
        )
        add_pset(f, crah, "Pset_DCM_CRAH", {
            "Location": "Perimeter",
            "Tile": tile,
            "Width_mm": PERIM_CRAH_W,
            "Depth_mm": PERIM_CRAH_D,
            "Height_mm": PERIM_CRAH_H,
            "Capacity_kW": 100.0,
            "Airflow_m3h": 20000.0,
            "FrontFacing": "NORTH",
            "PipeSize": "DN100",
        })

    # -------------------------------------------------------------------------
    # 5. PDUs (6 x IfcElectricDistributionBoard / USERDEFINED / "PDU")
    # -------------------------------------------------------------------------
    for pname, row_id, tile, x_min, y_min, facing in PDUS:
        cx = x_min + PDU_W / 2.0
        cy = y_min + PDU_D / 2.0
        pdu = create_element(
            f, storey, "IfcElectricDistributionBoard", pname,
            predefined_type="USERDEFINED", object_type="PDU",
        )
        pdu.Representation = make_rect_box_rep(f, body_ctx, PDU_W, PDU_D, PDU_H)
        ifcopenshell.api.run(
            "geometry.edit_object_placement", f, product=pdu,
            matrix=make_placement_matrix(cx, cy, Z_FFL, facing_yaw(facing)),
        )
        add_pset(f, pdu, "Pset_DCM_PDU", {
            "ServesRow": row_id,
            "Tile": tile,
            "Width_mm": PDU_W,
            "Depth_mm": PDU_D,
            "Height_mm": PDU_H,
            "Capacity_kVA": 225.0,
            "FrontFacing": facing,
            "DedicatedSpaceHeight_mm": 1800.0,
            "WorkingClearance_mm": 900.0,
        })

    # -------------------------------------------------------------------------
    # 6. COLD AISLE CONTAINMENT (4 roof panels + 8 end doors)
    # -------------------------------------------------------------------------
    for mark, y_aisle in CONTAINMENT_AISLES:
        for pid, x0, x1 in CAC_ROOF_PANELS_X:
            rname = f"{mark}-ROOF-{pid}"
            roof = create_element(
                f, storey, "IfcCovering", rname,
                predefined_type="USERDEFINED", object_type="ContainmentRoof",
            )
            roof.Representation = make_rect_box_rep(f, body_ctx, x1 - x0, CAC_ROOF_W, CAC_ROOF_THK)
            ifcopenshell.api.run(
                "geometry.edit_object_placement", f, product=roof,
                matrix=make_placement_matrix((x0 + x1) / 2.0, y_aisle, CAC_ROOF_Z0, 0.0),
            )
            add_pset(f, roof, "Pset_DCM_Containment", {
                "AisleMark": mark,
                "ComponentType": "RoofPanel",
                "RoofWidth_mm": CAC_ROOF_W,
                "RoofThickness_mm": CAC_ROOF_THK,
                "RoofElevation_mm": CAC_ROOF_Z0,
            })

        for did, x0, x1 in CAC_DOOR_SPANS_X:
            dname = f"{mark}-DOOR-{did}"
            door = create_element(
                f, storey, "IfcDoor", dname,
                predefined_type="USERDEFINED", object_type="ContainmentDoor",
            )
            door.Representation = make_rect_box_rep(f, body_ctx, x1 - x0, CAC_ROOF_W, CAC_DOOR_H)
            ifcopenshell.api.run(
                "geometry.edit_object_placement", f, product=door,
                matrix=make_placement_matrix((x0 + x1) / 2.0, y_aisle, Z_FFL, 0.0),
            )
            add_pset(f, door, "Pset_DCM_Containment", {
                "AisleMark": mark,
                "ComponentType": "EndDoor",
                "DoorThickness_mm": CAC_DOOR_THK,
                "DoorHeight_mm": CAC_DOOR_H,
                "DoorWidth_mm": CAC_ROOF_W,
            })

    # -------------------------------------------------------------------------
    # 7. SPRINKLER HEADS (63 ceiling + 16 in-aisle = 79 IfcFireSuppressionTerminal)
    # -------------------------------------------------------------------------
    ceil_h = Z_SOFFIT - Z_CEIL_SPRINKLER  # 254.0 mm
    sp_idx = 0
    for sy in CEIL_SP_YS:
        for sx in CEIL_SP_XS:
            sp_idx += 1
            hx, hy = CEIL_SP_RELOCATIONS.get((sx, sy), (sx, sy))
            sp = create_element(
                f, storey, "IfcFireSuppressionTerminal", f"SP-CEIL-{sp_idx:02d}",
                predefined_type="SPRINKLER",
            )
            sp.Representation = make_cylinder_rep(f, body_ctx, SP_HEAD_RADIUS, ceil_h, axis="Z")
            ifcopenshell.api.run(
                "geometry.edit_object_placement", f, product=sp,
                matrix=make_placement_matrix(hx, hy, Z_CEIL_SPRINKLER, 0.0),
            )
            add_pset(f, sp, "Pset_DCM_Sprinkler", {
                "MountType": "Ceiling",
                "DeflectorElevation_mm": Z_CEIL_SPRINKLER,
                "RequiredClearanceBelow_mm": 460.0,
                "NFPA13ObstructionZone_mm": 450.0,
                "GridSpacingX_mm": 3000.0,
                "GridSpacingY_mm": 3000.0,
            })

    aisle_h = CAC_ROOF_Z0 - Z_AISLE_SPRINKLER  # 110.0 mm
    for mark, y_aisle in CONTAINMENT_AISLES:
        for idx, sx in enumerate(AISLE_SP_XS, start=1):
            sp = create_element(
                f, storey, "IfcFireSuppressionTerminal", f"SP-{mark}-{idx:02d}",
                predefined_type="SPRINKLER",
            )
            sp.Representation = make_cylinder_rep(f, body_ctx, SP_HEAD_RADIUS, aisle_h, axis="Z")
            ifcopenshell.api.run(
                "geometry.edit_object_placement", f, product=sp,
                matrix=make_placement_matrix(sx, y_aisle, Z_AISLE_SPRINKLER, 0.0),
            )
            add_pset(f, sp, "Pset_DCM_Sprinkler", {
                "MountType": "SubContainment",
                "AisleMark": mark,
                "DeflectorElevation_mm": Z_AISLE_SPRINKLER,
                "RequiredClearanceBelow_mm": 460.0,
                "NFPA13ObstructionZone_mm": 450.0,
            })

    # -------------------------------------------------------------------------
    # 8. MEP SERVICE 1: TELECOM CABLE TRAY (683 x 127 mm, OVERHEAD Z=2740..2867)
    # -------------------------------------------------------------------------
    tray_hw = TRAY_W / 2.0  # 341.5 mm
    tray_z1 = TRAY_Z0 + TRAY_H
    tray_segments = [
        ("TRAY-ENTRY",  ENTRY_X,            Y_CD - tray_hw, TRUNK_X - tray_hw, Y_CD + tray_hw, "Entry"),
        ("TRAY-TRUNK",  TRUNK_X - tray_hw,  Y_AB - tray_hw, TRUNK_X + tray_hw, Y_EF + tray_hw, "Trunk"),
        ("TRAY-BR-AB",  TRUNK_X + tray_hw,  Y_AB - tray_hw, X_END_AB,          Y_AB + tray_hw, "Branch"),
        ("TRAY-BR-CD",  TRUNK_X + tray_hw,  Y_CD - tray_hw, X_END_CD,          Y_CD + tray_hw, "Branch"),
        ("TRAY-BR-EF",  TRUNK_X + tray_hw,  Y_EF - tray_hw, X_END_EF,          Y_EF + tray_hw, "Branch"),
    ]
    for sname, x0, y0, x1, y1, role in tray_segments:
        el = place_axis_box_segment(
            f, storey, body_ctx, "IfcCableCarrierSegment", "CABLETRAYSEGMENT",
            sname, x0, y0, TRAY_Z0, x1, y1, tray_z1,
        )
        add_pset(f, el, "Pset_DCM_CableTray", {
            "Service": "Telecom",
            "PathwayMark": "T-1",
            "Role": role,
            "Width_mm": TRAY_W,
            "Height_mm": TRAY_H,
            "BottomElevation_mm": TRAY_Z0,
            "CenterElevation_mm": TRAY_ZC,
            "TopElevation_mm": tray_z1,
            "Tier": "Overhead",
            "MinPowerSeparation_mm": 300.0,
        })

    # -------------------------------------------------------------------------
    # 9. MEP SERVICE 2: POWER BUSWAY (128 x 147 mm, UNDER-FLOOR Z=-300..-153)
    # -------------------------------------------------------------------------
    bus_hw = BUS_W / 2.0  # 64.0 mm
    bus_z1 = BUS_Z0 + BUS_H
    bus_segments = [
        ("BUSWAY-ENTRY",  ENTRY_X,           Y_CD - bus_hw, TRUNK_X - bus_hw, Y_CD + bus_hw, "Entry"),
        ("BUSWAY-TRUNK",  TRUNK_X - bus_hw,  Y_AB - bus_hw, TRUNK_X + bus_hw, Y_EF + bus_hw, "Trunk"),
        ("BUSWAY-BR-AB",  TRUNK_X + bus_hw,  Y_AB - bus_hw, X_END_AB,         Y_AB + bus_hw, "Branch"),
        ("BUSWAY-BR-CD",  TRUNK_X + bus_hw,  Y_CD - bus_hw, X_END_CD,         Y_CD + bus_hw, "Branch"),
        ("BUSWAY-BR-EF",  TRUNK_X + bus_hw,  Y_EF - bus_hw, X_END_EF,         Y_EF + bus_hw, "Branch"),
    ]
    for sname, x0, y0, x1, y1, role in bus_segments:
        el = place_axis_box_segment(
            f, storey, body_ctx, "IfcCableSegment", "BUSBARSEGMENT",
            sname, x0, y0, BUS_Z0, x1, y1, bus_z1,
        )
        add_pset(f, el, "Pset_DCM_Busway", {
            "Service": "Power",
            "PathwayMark": "PW-1",
            "Role": role,
            "Width_mm": BUS_W,
            "Height_mm": BUS_H,
            "BottomElevation_mm": BUS_Z0,
            "CenterElevation_mm": BUS_ZC,
            "TopElevation_mm": bus_z1,
            "Tier": "UnderFloor",
            "MaxSupportSpacing_mm": 1500.0,
        })

    # -------------------------------------------------------------------------
    # 10. MEP SERVICE 3: CHILLED WATER PIPE (OD 114.3 + 2x25.4 = 165.1 mm,
    #     UNDER-FLOOR Z = -700..-534.9, Z_c = -617.45 mm)
    # -------------------------------------------------------------------------
    chw_z1 = CHW_Z0 + CHW_OD
    chw_segments = [
        ("CHW-ENTRY",    (ENTRY_X,         Y_CD,            CHW_ZC), (TRUNK_X - CHW_R, Y_CD,          CHW_ZC), "Entry"),
        ("CHW-TRUNK",    (TRUNK_X,         Y_PERIM - CHW_R, CHW_ZC), (TRUNK_X,         Y_EF + CHW_R,  CHW_ZC), "Trunk"),
        ("CHW-BR-PERIM", (TRUNK_X + CHW_R, Y_PERIM,         CHW_ZC), (X_END_PERIM,     Y_PERIM,       CHW_ZC), "Branch"),
        ("CHW-BR-AB",    (TRUNK_X + CHW_R, Y_AB,            CHW_ZC), (X_END_AB,        Y_AB,          CHW_ZC), "Branch"),
        ("CHW-BR-CD",    (TRUNK_X + CHW_R, Y_CD,            CHW_ZC), (X_END_CD,        Y_CD,          CHW_ZC), "Branch"),
        ("CHW-BR-EF",    (TRUNK_X + CHW_R, Y_EF,            CHW_ZC), (X_END_EF,        Y_EF,          CHW_ZC), "Branch"),
    ]
    for sname, p0, p1, role in chw_segments:
        el = place_pipe_segment(f, storey, body_ctx, sname, p0, p1, CHW_R)
        add_pset(f, el, "Pset_DCM_Pipe", {
            "Service": "ChilledWater",
            "PathwayMark": "CHW-1",
            "Role": role,
            "NominalDiameter_mm": 100.0,
            "OuterDiameter_mm": CHW_BARE_OD,
            "InsulationThickness_mm": CHW_INSUL,
            "InsulatedOuterDiameter_mm": CHW_OD,
            "BottomElevation_mm": CHW_Z0,
            "CenterElevation_mm": CHW_ZC,
            "TopElevation_mm": chw_z1,
            "Tier": "UnderFloor",
        })

    normalize_deterministic(f, out_path)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    f.write(out_path)
    return out_path


if __name__ == "__main__":
    written = build_model(OUT_PATH)
    print(f"Wrote IFC4 model to {written}")
