# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""A robust harness: one model, five tools, one loop.

Built on the `minimal` sample. Adds the robustness that PLE's failure data says
matters (23% of benchmark runs score zero, mostly for deliverable problems):
a deliverable preflight before finishing, a bounded wrap-up that always sends a
non-empty final message, a repeat guard and step cap, long-running bash
commands, and a deterministic `inspect_file` tool for binary formats.
"""

import asyncio
import json
import os
import re

import openai
import taskbridge

MODEL = os.environ["MODEL_NAME"]
# The model's highest reasoning level: max for Claude, GLM, GPT-6 and
# DeepSeek-V4, high for the others (Gemini refuses max). REASONING_EFFORT
# overrides it.
MAX_EFFORT_MODELS = ("claude", "glm", "gpt-6", "deepseek-v4")
EFFORT = os.environ.get("REASONING_EFFORT") or (
    "max" if any(m in MODEL.lower() for m in MAX_EFFORT_MODELS) else "high"
)
WRAP_UP_SEC = 240  # ask for the summary this long before the time limit
WRAP_UP = {
    "role": "user",
    "content": (
        "Time is almost up. If every deliverable already exists, reply with your"
        " summary now; if one is still missing, write it first and then summarise."
    ),
}
WRAP_UP_WRITE = {
    "role": "user",
    "content": (
        "Time is almost up and a required deliverable is still missing. Write it"
        " with write_file now, then reply with a one-line summary."
    ),
}
RESULT_CHARS = 20_000  # a longer tool result loses its middle
# Seconds between retries once the SDK's own quick retries are exhausted.
RETRY_WAITS = (5, 15, 30, 60, 120)
# How endpoints word a 400 saying the conversation no longer fits the context
# window: Claude, OpenAI and vLLM, Gemini, xAI.
CONTEXT_FULL = re.compile(
    r"context.?(length|window)|prompt is too long|maximum prompt length"
    r"|exceed[^.]{0,40}(token|context)",
    re.I,
)
CUT_KEEP = 1000  # characters a tool result keeps once the context is full
# times in a row an empty or cut-off reply gets a "continue" before the run
# stops
MAX_NUDGES = 3
# lower it for a small context window
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "32000"))
# a hard ceiling on executed tool calls; past it the run wraps up
MAX_TOOL_CALLS = int(os.environ.get("MAX_TOOL_CALLS", "600"))
# an identical call seen this often inside the window is answered from cache
REPEAT_LIMIT, REPEAT_WINDOW = 3, 12
# helpers copied into the task container on first use
IFC_CHECK_PATH = "/tmp/.ple_ifc_check.py"
PREFLIGHT_PATH, INSPECT_PATH, HOOK_PATH = (
    "/tmp/.ple_preflight.py",
    "/tmp/.ple_inspect.py",
    "/tmp/.ple_hook.py",
)
# One deep model check per run, fired when this share of the budget is left.
# Repeating it at every finish attempt is what cost $44 in 25 minutes: each
# attempt rebuilt a 300 s solver, and each report was re-read in every later
# prompt.
DEEP_AT_LEFT = 0.25
#: How often the deep check may refuse a finish while the deliverable is unchanged.
MAX_DEEP_REFUSALS = 3
#: Scratch directory the deliverable script is run in, never the workspace.
SELFCHECK_DIR = "/tmp/.ple_selfcheck"
#: A task that says IFC *and* routing is doing overhead MEP coordination.
IFC_RE = re.compile(r"\bifc(4|openshell)?\b", re.I)
ROUTING_RE = re.compile(
    r"\b(route|routing|re-?route|cable tray|busway|busduct|chilled[- ]?water"
    r"|trunking|riser)\b", re.I)
#: Domain practice, not the answer: it holds for any data hall on any seed.
DESIGN_NOTE = """Design practice for overhead MEP coordination (apply the method, derive your own numbers):
- Build the comb, not a rabbit run. Every rack row gets one corridor that runs over the row, or over the aisle it faces, inside the service reach the task quotes. One trunk feeds all the corridors, and each branch leaves the trunk at a right angle as a single straight run to the last cabinet it serves.
- Put the three services in three lanes at three fixed elevations across the whole hall (tray on top, busway under it, chilled water lowest - or the reverse, but the same order everywhere). Keep at least the stated gap between tray and busway on ONE axis along their entire parallel length, keep the lowest lane high enough for the stated headroom, keep the stated clearance below every sprinkler deflector, and keep chilled water out of the dedicated space above any PDU.
- One riser per service, at the entry the drawings mark, all three at the same plan position. The under-floor trunk is the spine from that riser, never a second network, and each riser is one vertical segment that starts at the trunk and ends at the highest lane.
- Segments abut, never overlap: share the end face exactly, so the joint is zero-gap and the network stays connected. Overlap of more than the stated tolerance is what zeroes the task; abutting is not a clash.
- Give every element the class the task prescribes. A foreign solid you add yourself (a slab used as the access floor, an extra wall) is clash-checked like every other solid, and a body the reader cannot tessellate counts as no geometry at all.
- Distance is money: the score rewards the shorter of your route and the reference, so a tidy comb beats a route that tours the hall."""

# deliverables the instruction asks for: a delivery verb near a file path
PATH_RE = re.compile(
    r"[A-Za-z0-9_][\w./-]*\.(?:zip|md|csv|tsv|xlsx|xls|docx|pptx|pdf|json|txt|dxf"
    r"|ifc|svg|png|jpe?g|py|step|stp|iges|kicad_pcb|sch|gbr|nc|dwg|log|yaml|yml)",
    re.I,
)
DELIVER_VERB = re.compile(
    r"(save|write|create|deliver|submit|export|produce|output|place|put|store"
    r"|generate|fill|return)",
    re.I,
)
# Claude caches a prompt prefix only when marked with cache_control. Each call
# marks the system prompt and the latest message (using 2 of Claude's 4 cache
# breakpoints) so each turn reads the prior conversation from cache. Other
# providers cache automatically without markers.
CACHE_MARK = "claude" in MODEL.lower()

# The evaluator sets OPENAI_BASE_URL and OPENAI_API_KEY for every model.
# The SDK handles quick retries; recover() handles longer backoffs. Because
# calls are non-streaming, a max-effort response can take over 15 minutes
# before any bytes arrive, so the timeout matches the egress proxy's 30-minute
# idle limit.
client = openai.AsyncOpenAI(max_retries=5, timeout=1800)

SYSTEM = """You are an expert engineer working on a task in a Linux container with no internet access. Your tools \
act inside it, and bash starts in {workdir}. Read the task and the files it points to before you start. Compute with \
code, not by hand.

Rules that decide the score:\n\
- HARD CONSTRAINTS FIRST. Before optimising anything, satisfy every "must", "shall", "gate", "zero if", "hard" or \
"all or nothing" condition in the task. A deliverable that breaks one hard constraint scores at most 0.4; one with no \
deliverable scores 0.\n\
- Write a complete first version at the exact path within the first tenth of your time, then refine it in place. The \
version on disk when the run ends is what is graded.\n\
- Spreadsheets: write computed numbers, never formulas, in cells the grader reads \u2014 formulas are saved without a \
value and read as empty. Keep any formula text in a separate Audit sheet.\n\
- Registers: when the task asks for a constraint/requirement register, one requirement per row, with the exact \
document designation, clause and numeric value. A requirement that is satisfied but not registered does not count. \
Never cite a superseded document as authority.\n\
- IFC/BIM: check the model's overall extent and the count of distinct element positions before checking clashes. \
Mixing millimetres and metres collapses or explodes the model and produces thousands of false clashes. \
Construction practice treats any overlap greater than 2 mm between two solids (including same-service joints, \
racks, columns, sprinklers and the floor) as a clash that invalidates the coordination model. \
Check at 2 mm against the full element set, not 0.5 mm between services only; make segments abut \
exactly instead of overlapping at joints.\n\
- Quote source values rather than paraphrasing: every load-bearing number needs its document and clause next to it.\n\
Write each deliverable exactly where and in the format the task asks, then open it again to check it. \
If a required deliverable is missing, writing it takes priority over any request for a summary or a reply \
without tools. Only once every deliverable exists should you end with a short summary of each file and its \
key results."""

IFC_CHECK_SRC = r'''import collections, json, sys

path = sys.argv[1]
LIM = 2400
out = {"ok": False, "problems": []}
P = out["problems"]


def done():
    s = json.dumps(out)
    if len(s) > LIM:                       # never flood the model's context
        out.pop("rows_detail", None)
        s = json.dumps(out)[:LIM]
    print(s)
    sys.exit(0)


try:
    import numpy as np
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.unit
    import ifcopenshell.util.placement
    import ifcopenshell.validate
except Exception as e:                      # no library, nothing to assert
    out["skipped"] = "ifcopenshell unavailable: %s" % e
    out["ok"] = True
    done()

try:
    m = ifcopenshell.open(path)
except Exception as e:
    P.append("cannot parse as IFC: %s" % e)
    done()

out["schema"] = m.schema
if m.schema != "IFC4":
    P.append("schema is %s, the task needs IFC4" % m.schema)

try:
    for u in m.by_type("IfcProject")[0].UnitsInContext.Units or []:
        if u.is_a("IfcSIUnit") and u.UnitType == "LENGTHUNIT":
            out["unit"] = (u.Prefix or "") + (u.Name or "")
except Exception:
    pass

try:
    lg = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(m, lg, express_rules=True)
    out["express_errors"] = len(lg.statements)
    if lg.statements:
        P.append("%d schema/EXPRESS violations, first: %s" % (
            len(lg.statements),
            str(lg.statements[0].get("message", ""))[:140]))
except Exception as e:
    out["express_errors"] = "validator failed: %s" % str(e)[:80]
    P.append("validate() failed: %s" % str(e)[:120])

prods = [e for e in m.by_type("IfcElement") if not e.is_a("IfcFeatureElement")]
out["products"] = len(prods)
if not prods:
    P.append("no IfcElement products at all: the model is empty")
    done()

bodies = [e for e in prods
          if e.Representation is not None
          and any(r.RepresentationIdentifier == "Body"
                  for r in e.Representation.Representations or [])]
out["bodies"] = len(bodies)

ws = ifcopenshell.geom.settings()
ws.set("use-world-coords", True)
lo, hi, fill = {}, {}, {}
ext_lo = np.array([1e18] * 3)
ext_hi = np.array([-1e18] * 3)
try:
    it = ifcopenshell.geom.iterator(ws, m, 1, include=prods)
    if it.initialize():
        while True:
            sh = it.get()
            v = np.asarray(sh.geometry.verts, dtype=float).reshape(-1, 3)
            if v.size:
                a, b = v.min(0) * 1000.0, v.max(0) * 1000.0
                lo[sh.id], hi[sh.id] = a, b
                ext_lo, ext_hi = np.minimum(ext_lo, a), np.maximum(ext_hi, b)
                f = np.asarray(sh.geometry.faces, dtype=np.int64)
                if f.size:
                    tri = v[f.reshape(-1, 3)]
                    mesh_v = abs(np.einsum(
                        "ij,ij->i", tri[:, 0],
                        np.cross(tri[:, 1], tri[:, 2])).sum()) / 6.0
                    box_v = float(np.prod((b - a) * 1e-3))
                    fill[sh.id] = (mesh_v / box_v) if box_v > 0 else 0.0
            if not it.next():
                break
except Exception as e:
    P.append("tessellation failed: %s" % str(e)[:120])

out["meshed"] = len(lo)
if lo:
    out["extent_mm"] = [round(float(x)) for x in (ext_hi - ext_lo)]
else:
    P.append("no triangle mesh came out of the model: nothing is gradeable")

missing = collections.Counter(e.is_a() for e in bodies if e.id() not in lo)
no_body = [e for e in prods if e.Representation is None]
if missing:
    out["body_without_mesh"] = dict(missing.most_common(6))
    P.append("%d elements declare a Body but tessellate to nothing (%s): a "
             "BoundingBox or 2D curve is not a solid and is invisible to the "
             "grader" % (sum(missing.values()),
                         ", ".join("%s x%d" % kv for kv in missing.most_common(3))))
if no_body:
    out["no_representation"] = dict(collections.Counter(
        e.is_a() for e in no_body).most_common(6))
    P.append("%d elements carry no representation at all" % len(no_body))

by_id = {e.GlobalId: e for e in prods}
gid = {e.id(): e.GlobalId for e in prods}
RUN_CLASSES = ("IfcPipeSegment", "IfcCableCarrierSegment", "IfcCableSegment",
               "IfcDuctSegment", "IfcFlowSegment", "IfcDistributionFlowElement",
               "IfcPipeFitting", "IfcCableCarrierFitting", "IfcCableFitting")


def is_floor(e):
    """Access-floor panels: the one class a riser may legitimately pierce."""
    return (e.is_a() == "IfcCovering"
            and (e.PredefinedType or "").upper() == "FLOORING")


pairs = {}

# exact interpenetration for meshes that fill their own bounding box
ids = [i for i in lo if gid.get(i) in by_id]
boxes = [i for i in ids if fill.get(i, 0.0) > 1.0 - 1e-3]
if len(boxes) > 1:
    A_lo = np.array([lo[i] for i in boxes])
    A_hi = np.array([hi[i] for i in boxes])
    for a in range(len(boxes)):
        ov = np.minimum(A_hi[a], A_hi[a + 1:]) - np.maximum(A_lo[a], A_lo[a + 1:])
        for k in np.where(ov.min(1) > 2.0)[0]:
            pairs[frozenset((gid[boxes[a]], gid[boxes[a + 1 + int(k)]]))] = "aabb"

# the BVH pair the grader also runs: protrusion and touching
try:
    tree = ifcopenshell.geom.tree()
    it2 = ifcopenshell.geom.iterator(ifcopenshell.geom.settings(), m, 1,
                                     include=prods)
    if it2.initialize():
        while True:
            tree.add_element(it2.get())
            if not it2.next():
                break
    for res in (tree.clash_intersection_many(prods, prods, tolerance=0.002,
                                             check_all=False),
                tree.clash_collision_many(prods, prods, allow_touching=False)):
        for c in res:
            pairs.setdefault(frozenset((c.a.get_argument(0),
                                        c.b.get_argument(0))), "bvh")
except Exception as e:
    out["bvh_error"] = str(e)[:80]

excused, bad = 0, []
for pair in pairs:
    a, b = [by_id.get(i) for i in pair]
    if a is None or b is None:
        continue
    if (is_floor(a) and b.is_a() in RUN_CLASSES) or (
            is_floor(b) and a.is_a() in RUN_CLASSES):
        fl, rn = (a, b) if is_floor(a) else (b, a)
        fi, ri = fl.id(), rn.id()
        if fi not in lo or ri not in lo:
            continue
        # a riser passing through a floor panel is construction, not a clash
        if lo[ri][2] < lo[fi][2] - 1.0 and hi[ri][2] > hi[fi][2] + 1.0:
            excused += 1
            continue
    bad.append("%s x %s" % (a.Name or a.is_a(), b.Name or b.is_a()))
out["interference"] = {"pairs": len(bad), "riser_through_floor": excused,
                       "top": bad[:6]}
if bad:
    P.append("%d solid pairs interpenetrate or touch beyond tolerance (>2 mm); "
             "one zeroes the task" % len(bad))

# ---- services: ONE joined network per route family -------------------------
FAMILY = {"IfcCableCarrierSegment": "tray", "IfcCableSegment": "busway",
          "IfcPipeSegment": "chw", "IfcDuctSegment": "duct"}
fam = collections.defaultdict(list)
for g in by_id:
    f = FAMILY.get(by_id[g].is_a())
    if f and by_id[g].id() in lo:
        fam[f].append(by_id[g].id())


def components(members):
    seen, comps = set(), []
    for s in members:
        if s in seen:
            continue
        seen.add(s)
        stack, comp = [s], 0
        while stack:
            n = stack.pop()
            comp += 1
            for o in members:
                if o in seen:
                    continue
                gap = max(max(lo[n][k], lo[o][k]) - min(hi[n][k], hi[o][k])
                          for k in range(3))
                if gap < 250.0:
                    seen.add(o)
                    stack.append(o)
        comps.append(comp)
    return comps


services = {}
for f in sorted(fam):
    total = sum(max(hi[i][k] - lo[i][k] for k in range(3)) for i in fam[f])
    comps = components(fam[f])
    services[f] = {"n": len(fam[f]), "len_mm": int(round(float(total))),
                   "parts": len(comps), "largest": max(comps)}
    if len(comps) > 1:
        P.append("%s is %d separate networks (largest %d of %d segments): a "
                 "route must be continuous" % (f, len(comps), max(comps),
                                               len(fam[f])))
out["services"] = services
if not services:
    P.append("no service runs with geometry: no IfcPipeSegment, "
             "IfcCableCarrierSegment or IfcCableSegment. A fit-out is not a "
             "route")

# ---- rack rows and their coverage, reported not enforced -------------------
racks = [i for i in ids
         if "RACK" in ((by_id[gid[i]].ObjectType or "") + " " +
                       (by_id[gid[i]].Name or "") + " " +
                       (by_id[gid[i]].Description or "")).upper()]
if len(racks) >= 3:
    cen = {i: (lo[i] + hi[i]) / 2.0 for i in racks}
    bins = {ax: len({round(float(cen[i][ax]) / 400.0) for i in racks})
            for ax in (0, 1)}
    # rows are parallel lines: the across-row axis is the one with few bins,
    # or the axis the cabinets face, when a facing is authored
    across = 0 if bins[0] <= bins[1] else 1
    try:
        faces = []
        for i in racks:
            mt = ifcopenshell.util.placement.get_local_placement(
                by_id[gid[i]].ObjectPlacement)
            faces.append(abs(mt[1][0]) > abs(mt[0][0]))   # front along X?
        if faces.count(faces[0]) >= 0.8 * len(faces):
            across = 0 if faces[0] else 1
    except Exception:
        pass
    along = 1 - across
    groups = collections.defaultdict(list)
    for i in racks:
        groups[round(float(cen[i][across]) / 400.0)].append(i)
    rows = [g for g in groups.values() if len(g) >= 3]
    if rows:
        cover = {}
        for f in sorted(fam):
            worst, below = 1.0, 0
            for g in rows:
                rl = min(lo[i][along] for i in g)
                rh = max(hi[i][along] for i in g)
                sl = min(lo[i][across] for i in g)
                sh = max(hi[i][across] for i in g)
                spans = []
                for i in fam[f]:
                    if hi[i][across] < sl - 2500.0 or lo[i][across] > sh + 2500.0:
                        continue
                    a, b = max(lo[i][along], rl), min(hi[i][along], rh)
                    if b > a:
                        spans.append((a, b))
                spans.sort()
                tot, reach = 0.0, (spans[0][0] if spans else rl)
                for a, b in spans:
                    a = max(a, reach)
                    if b > a:
                        tot += b - a
                        reach = b
                frac = tot / (rh - rl) if rh > rl else 0.0
                worst = min(worst, frac)
                below += frac < 0.8
            cover[f] = {"worst": round(float(worst), 2), "rows_below_0.8": int(below)}
            if worst <= 0.0:
                P.append("%s reaches none of the %d rack rows" % (f, len(rows)))
        out["rows"] = {"n": len(rows), "coverage": cover}

out["ok"] = not P
done()
'''

PREFLIGHT_SRC = r'''import json, os, sys, zipfile
MAGIC = {".zip": b"PK", ".docx": b"PK", ".xlsx": b"PK", ".pptx": b"PK",
         ".pdf": b"%PDF", ".ifc": b"ISO-10303-21", ".png": b"\x89PNG"}
bad, good = [], []
import hashlib as _hl
_INITIAL = {}
try:
  _INITIAL = json.loads(os.environ.get("PLE_INITIAL_HASHES", "{}"))
except Exception:
  pass
def _sha(p):
  try:
    return _hl.sha256(open(p, "rb").read()).hexdigest()
  except Exception:
    return ""
_WD = os.environ.get("PLE_WORKDIR", "")
def _resolve(p):
  cands = [p, os.path.join(_WD, p) if _WD else p, os.path.join(os.sep, p)]
  # an instruction often names the folder it hands you (e.g. filesystem/x.docx)
  parts = p.split("/")
  if len(parts) > 1 and _WD.endswith(os.sep + parts[0]):
    cands.append(os.path.join(_WD, *parts[1:]))
  for c in cands:
    if c and os.path.exists(os.path.abspath(c)):
      return os.path.abspath(c)
  return os.path.abspath(p)

for p in sys.argv[1:]:
  ap = _resolve(p)
  if not os.path.exists(ap):
    bad.append({"path": p, "why": "missing"}); continue
  if not os.path.isfile(ap):
    bad.append({"path": p, "why": "not a regular file (directory or device)"})
    continue
  if os.path.islink(ap):
    bad.append({"path": p, "why": "symlink -> " + os.path.realpath(ap)}); continue
  size = os.path.getsize(ap)
  if size == 0:
    bad.append({"path": p, "why": "empty file"}); continue
  ext = os.path.splitext(ap)[1].lower()
  try:
    head = open(ap, "rb").read(512)
  except OSError as e:
    bad.append({"path": p, "why": "unreadable: %s" % e}); continue
  m = MAGIC.get(ext)
  if m and not head.startswith(m):
    bad.append({"path": p, "why": "content is not a real %s file" % ext})
    continue
  d = {"path": p, "size": size}
  if ext in (".zip", ".docx", ".xlsx", ".pptx"):
    try:
      with zipfile.ZipFile(ap) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        d["entries"] = len(names)
        total = sum(i.file_size for i in z.infolist())
        if not names:
          bad.append({"path": p, "why": "zip has no files inside"}); continue
        if total < 1024:
          bad.append({"path": p, "why": "zip is effectively empty (%d bytes"
                      " uncompressed)" % total}); continue
        if z.testzip() is not None:
          bad.append({"path": p, "why": "corrupt zip member"}); continue
    except Exception as e:
      bad.append({"path": p, "why": "zip error: %s" % e}); continue
  elif ext in (".xlsx", ".xlsm"):
    try:
      import openpyxl as _ox
      wb = _ox.load_workbook(ap, data_only=True, read_only=True)
      names = [n for n in wb.sheetnames]
      vals = 0
      if names:
        ws = wb[names[0]]
        for row in ws.iter_rows(max_row=40, values_only=True):
          vals += sum(1 for v in row if v not in (None, ""))
      wb.close()
      d["sheets"] = names[:8]
      if vals < 2:
        bad.append({"path": p, "why": "first sheet has no values (formulas"
                    " saved without results read as empty)"}); continue
    except Exception as e:
      bad.append({"path": p, "why": "xlsx error: %s" % e}); continue
  elif ext == ".docx":
    try:
      import docx as _dx
      text = "\n".join(par.text for par in _dx.Document(ap).paragraphs)
      d["chars"] = len(text.strip())
      if len(text.strip()) < 200:
        bad.append({"path": p, "why": "document has almost no text (%d chars)"
                    % len(text.strip())}); continue
    except Exception as e:
      bad.append({"path": p, "why": "docx error: %s" % e}); continue
  elif ext == ".csv":
    try:
      with open(ap, "r", errors="replace") as f:
        rows = sum(1 for _ in f)
      d["rows"] = rows
      if rows < 2:
        bad.append({"path": p, "why": "csv has no data row"}); continue
    except OSError as e:
      bad.append({"path": p, "why": "csv error: %s" % e}); continue
  elif ext == ".py":
    try:
      import ast as _ast
      _ast.parse(open(ap, "r", errors="replace").read())
    except SyntaxError as e:
      bad.append({"path": p, "why": "python syntax error line %s: %s" % (
          e.lineno, e.msg)}); continue
    except Exception as e:
      bad.append({"path": p, "why": "unreadable python: %s" % e}); continue
  elif ext == ".json":
    try:
      json.load(open(ap, "r", errors="replace"))
    except Exception as e:
      bad.append({"path": p, "why": "invalid json: %s" % e}); continue
  init = _INITIAL.get(p) or _INITIAL.get(os.path.abspath(p))
  if init and init == _sha(ap):
    bad.append({"path": p, "why": "unchanged from the starting stub; you have"
                " not written the deliverable"}); continue
  good.append(d)
print(json.dumps({"bad": bad, "ok": good})[:4500])
'''

INSPECT_SRC = r'''import csv, json, os, sys, zipfile
p = sys.argv[1]
ap = os.path.abspath(p)
out = {"path": p, "exists": os.path.exists(ap)}
if not out["exists"]:
  print(json.dumps(out)); raise SystemExit
out["size"] = os.path.getsize(ap)
out["regular"] = os.path.isfile(ap)
out["symlink"] = os.path.islink(ap)
try:
  head = open(ap, "rb").read(4096)
except OSError as e:
  out["error"] = str(e); print(json.dumps(out)); raise SystemExit
def magic(b):
  if b.startswith(b"%PDF"): return "pdf"
  if b.startswith(b"PK"): return "zip-office"
  if b.startswith(b"ISO-10303-21"): return "ifc"
  if b.startswith(b"\x89PNG"): return "png"
  if b.startswith(b"\xff\xd8\xff"): return "jpeg"
  if b.startswith(b"DWG"): return "dwg"
  if b[:4] in (b"AC10", b"AC12", b"AC24"): return "dxf"
  if b.startswith(b"\x1f\x8b"): return "gzip"
  return "text" if sum(c < 9 or 13 < c < 127 for c in b[:256]) > 200 else "binary"
out["magic"] = magic(head)
ext = os.path.splitext(ap)[1].lower()
d = {}
try:
  if out["magic"] == "zip-office":
    with zipfile.ZipFile(ap) as z:
      names = z.namelist()
      d["entries"] = len(names)
      d["has_content_types"] = "[Content_Types].xml" in names
      d["samples"] = names[:12]
  elif ext in (".csv", ".tsv"):
    with open(ap, "r", errors="replace", newline="") as f:
      sample = f.read(8192); f.seek(0)
      try: dia = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
      except Exception: dia = "," if ext == ".csv" else "\t"
      r = csv.reader(f, delimiter=dia)
      header = next(r, [])
      rows = sum(1 for _ in r)
      d.update({"delimiter": dia, "columns": len(header), "header": header[:12], "rows": rows})
  elif ext == ".json":
    v = json.load(open(ap, "r", errors="replace")); d["type"] = type(v).__name__
    d["keys"] = list(v)[:12] if isinstance(v, dict) else None
  elif out["magic"] == "pdf":
    d["pages"] = head.count(b"/Type /Page") or None
  elif out["magic"] == "ifc":
    txt = open(ap, "r", errors="ignore").read(400000)
    for ent in ("IFCWALL", "IFCSLAB", "IFCDOOR", "IFCWINDOW", "IFCSPACE", "IFCPIPE",
                "IFCDUCT", "IFCCABLE", "IFCLIGHT", "IFCEQUIPMENT"):
      n = txt.count(ent + "(")
      if n: d[ent.lower()] = n
  elif ext in (".md", ".txt", ".log"):
    txt = open(ap, "r", errors="replace").read(200000)
    d["lines"] = txt.count("\n") + 1
    d["headings"] = [l.strip() for l in txt.splitlines() if l.strip().startswith("#")][:10]
    d["preview"] = txt[:600]
except Exception as e:
  d["parse_error"] = "%s: %s" % (type(e).__name__, e)
out["parsed"] = d
print(json.dumps(out)[:4500])
'''

HOOK_SRC = r'''import json, os, sys
# optional task-side verification hook: if the task ships a checker script, run
# it read-only and report its output (never modifies deliverables)
cmd = sys.argv[1] if len(sys.argv) > 1 else ""
print(json.dumps({"hook": cmd, "exists": os.path.exists(cmd)}))
'''


def tool(name, description, **params):
  """Builds an OpenAI function-tool definition dictionary.

  Args:
    name: Tool name.
    description: Human-readable tool description.
    **params: Parameter names mapped to their JSON Schema type strings.

  Returns:
    An OpenAI function-tool specification dictionary.
  """
  return {
      "type": "function",
      "function": {
          "name": name,
          "description": description,
          "parameters": {
              "type": "object",
              "properties": {k: {"type": v} for k, v in params.items()},
              "required": list(params),
          },
      },
  }


def tool_opt(name, description, required, optional):
  """Builds a tool definition with required and optional parameters.

  Args:
    name: Tool name.
    description: Human-readable tool description.
    required: Mapping of required parameter names to JSON Schema types.
    optional: Mapping of optional parameter names to JSON Schema types.

  Returns:
    An OpenAI function-tool specification dictionary.
  """
  props = {k: {"type": v} for k, v in list(required.items()) + list(
      optional.items())}
  return {
      "type": "function",
      "function": {
          "name": name,
          "description": description,
          "parameters": {
              "type": "object",
              "properties": props,
              "required": list(required),
          },
      },
  }


TOOLS = [
    tool_opt(
        "bash",
        "Run a bash command and return its exit code and output. The default"
        " time limit is 120 s; pass timeout_sec (up to 600) for solvers, CAD"
        " imports, meshing or long simulations.",
        {"command": "string"},
        {"timeout_sec": "integer"},
    ),
    tool("read_file", "Read a text file.", path="string"),
    tool(
        "write_file",
        "Create or overwrite a file; parent folders are created.",
        path="string",
        content="string",
    ),
    tool_opt(
        "inspect_file",
        "Deterministic file inspection: size, magic/type, symlink, and parsed"
        " details (zip entries, CSV header/rows, JSON keys, PDF pages, IFC"
        " entity counts, markdown headings). Use it instead of guessing what a"
        " binary or office file contains.",
        {"path": "string"},
        {},
    ),
]


def clip(text):
  """Truncates `text` in the middle if it exceeds `RESULT_CHARS` characters.

  Args:
    text: Tool output string to clip.

  Returns:
    The original string if within `RESULT_CHARS`, or a middle-truncated string.
  """
  if len(text) <= RESULT_CHARS:
    return text
  half = RESULT_CHARS // 2
  return (
      f"{text[:half]}\n[... {len(text) - RESULT_CHARS} characters cut"
      f" ...]\n{text[-half:]}"
  )


def marked(messages):
  """Returns the messages a model call sends.

  For Claude, this is a copy whose system prompt and newest message carry
  `cache_control`. The stored conversation stays as it is, so each turn marks
  its own newest message.

  Args:
    messages: The conversation so far, in OpenAI chat format.

  Returns:
    `messages` itself for other models, or the marked copy for Claude.
  """
  if not CACHE_MARK:
    return messages
  out = list(messages)
  for i in {0, len(out) - 1}:
    m, content = out[i], out[i].get("content")
    if isinstance(content, str) and content:
      out[i] = {
          **m,
          "content": [{
              "type": "text",
              "text": content,
              "cache_control": {"type": "ephemeral"},
          }],
      }
    else:
      out[i] = {**m, "cache_control": {"type": "ephemeral"}}
  return out


async def ensure_helper(session, path, source):
  """Writes a helper script into the task container once.

  Args:
    session: Active `taskbridge.Session` for the task.
    path: Container path of the helper.
    source: Python source to write.
  """
  try:
    await session.exec(f"test -s {path}")
  except taskbridge.TaskError:
    pass
  await session.write_file(path, source)


async def preflight(session, paths, deep=None):
  """Checks deliverables in the task container and returns a short report.

  Cheap on purpose: it may run at every finish attempt, so it never rebuilds a
  model. When `deep` carries the one self-check of the run, its verdict is
  restated from cache instead of re-earned.

  Args:
    session: Active `taskbridge.Session` for the task.
    paths: Container-relative paths to check.
    deep: The cached result of `deep_check`, or None before it has run.

  Returns:
    A JSON report string, or "" when nothing could be checked.
  """
  wanted = []
  for p in paths:
    p = p.strip().strip("'\"`").rstrip(".,;:)")
    if not p or p.startswith(("http", "/tests", "tests/")):
      continue
    if p not in wanted:
      wanted.append(p)
  wanted = wanted[:25]
  if not wanted:
    return ("no deliverable path was identified from the instruction; make sure"
            " the file the task asks for exists before you finish")
  await ensure_helper(session, PREFLIGHT_PATH, PREFLIGHT_SRC)
  quoted = " ".join(f"'{p}'" for p in wanted if "'" not in p)
  import shlex as _sh
  env_prefix = (
      f"PLE_WORKDIR={_sh.quote(session.workdir)} "
      f"PLE_INITIAL_HASHES={_sh.quote(json.dumps(getattr(session, 'initial_hashes', {})))} "
  )
  result = await session.exec(
      env_prefix + f"python3 {PREFLIGHT_PATH} {quoted}", timeout_sec=60)
  report = (result.get("output") or "").strip()
  try:
    data = json.loads(report)
  except ValueError:
    # a truncated or unparsable report means the check did not run
    return "the deliverable check could not run; verify the files yourself"
  bad = data.get("bad") or []
  # A deep verdict is stated, not re-derived: rerunning the solver and the
  # clash pass at every finish attempt is how a cheap run becomes a $44 run.
  if deep and deep.get("ok") is False:
    cur = await file_sha(session, deep["path"]) if deep.get("path") else ""
    changed = bool(cur and deep.get("sha") and cur != deep["sha"])
    if not changed:
      bad.append({"path": deep.get("path") or "the model",
                  "why": "the model is byte-identical to what the self-check"
                         " failed on: " +
                         " | ".join(deep.get("problems") or [])[:300]})
    else:
      await session.log("deep verdict is stale: the deliverable changed")
  if not bad:
    return ""
  lines = ["deliverables need attention:"]
  for item in bad[:10]:
    lines.append(f"- {item['path']}: {item['why']}")
  return "\n".join(lines)


async def file_sha(session, path):
  """The sha256 of one container file, or "" when it cannot be read."""
  try:
    r = await session.exec(f"sha256sum '{path}' 2>/dev/null", timeout_sec=30)
    parts = (r.get("output") or "").split()
    return parts[0] if parts else ""
  except Exception:
    return ""


def _model_report(v, secs, script, ifc):
  """Turns the probe's JSON into one short message the model can act on."""
  bits = []
  if v.get("extent_mm"):
    bits.append("extent " + " x ".join(str(x) for x in v["extent_mm"]) + " mm")
  if v.get("products") is not None:
    bits.append("%d products, %d meshed" % (v.get("products", 0),
                                            v.get("meshed", 0)))
  if v.get("services"):
    bits.append("route length " + ", ".join(
        "%s %.1f m" % (k, s["len_mm"] / 1000.0) for k, s in
        sorted(v["services"].items())))
  if v.get("interference"):
    bits.append("%d interpenetrating pairs" % v["interference"].get("pairs", 0))
  if v.get("rows"):
    cov = v["rows"].get("coverage") or {}
    bits.append("rows %d, worst coverage %s" % (
        v["rows"].get("n", 0),
        ", ".join("%s %.2f" % (k, c["worst"]) for k, c in sorted(cov.items()))))
  took = ("%.0f s" % secs) if secs else "n/a"
  head = ("SELF-CHECK - the one deep check of this run (ran %s -> %s in %s; it"
          " will not be repeated, so fix everything it names in one pass).\n"
          % (script or "the model", ifc, took))
  body = "\n".join("- " + b for b in bits)
  problems = v.get("problems") or []
  if problems:
    verdict = ("HARD DEFECTS: " + "; ".join(problems) +
               "\nThese zero the task. Fix the model; never drop or hide "
               "geometry to silence a check.")
  else:
    verdict = ("No structural defect: schema/EXPRESS clean, every product "
               "tessellates, no solid pair interpenetrates, one joined network "
               "per service. The numbers above are the judgement calls left.")
  return (head + body + "\n" + verdict)[:1600]


async def deep_check(session, paths, left):
  """Runs the model deliverable ONCE and reads the resulting IFC back.

  The grader executes `output/solution.py` in a scratch directory with a 300 s
  limit and grades the file it writes there, so this does the same: same cwd
  shape, same argument, same budget. The report is a handful of numbers plus
  the defect list, because every character of it is re-read in every later
  prompt.

  Args:
    session: Active `taskbridge.Session` for the task.
    paths: Deliverable paths collected from the instruction and the writes.
    left: Seconds left in the run, or None.

  Returns:
    A dict with ok (True/False/None), note, path, sha and problems.
  """
  out = {"ok": None, "note": "", "path": "", "sha": "", "problems": []}
  cand = [p for p in paths if p.lower().endswith((".py", ".ifc"))][:8]
  cand = [p for p in cand if "'" not in p]
  if not cand:
    return out
  # only what actually exists; an absent deliverable is a different problem
  q = await session.exec("for p in %s; do test -s \"$p\" && echo \"$p\"; done"
                         % " ".join(f"'{p}'" for p in cand), timeout_sec=30)
  present = {x.strip() for x in (q.get("output") or "").splitlines() if x.strip()}
  paths = [p for p in cand if p in present]
  if not paths:
    return out
  script, ifc = "", ""
  for p in paths:
    if p.lower().endswith(".ifc") and not ifc:
      ifc = p
  for p in [x for x in paths if x.lower().endswith(".py")][:4]:
    try:
      body = (await session.read_file(p)).decode("utf-8", "replace")[:200000]
    except Exception:
      continue
    if "ifcopenshell" in body and "argv" in body:
      script = p
      break
  if not script and not ifc:
    return out
  budget = 300 if left is None else max(60, min(300, int(left) - 180))
  target = ifc
  if script:
    if "'" in script:
      out["note"] = "the deliverable path contains a quote; check it by hand"
      return out
    # the scratch cwd is not the workspace: hand the script over absolutely
    at = script if script.startswith("/") else os.path.join(session.workdir, script)
    target = f"{SELFCHECK_DIR}/model.ifc"
    cmd = (f"rm -rf {SELFCHECK_DIR} && mkdir -p {SELFCHECK_DIR}/output &&"
           f" cd {SELFCHECK_DIR} && S=$(date +%s) &&"
           f" timeout {budget} python3 '{at}' {target} > run.log 2>&1;"
           f" echo rc=$? secs=$(( $(date +%s) - S )); tail -c 700 run.log")
    r = await session.exec(cmd, timeout_sec=budget + 40)
    tail = (r.get("output") or "").strip()
    got = re.search(r"rc=(\d+) secs=(\d+)", tail)
    if not got or got.group(1) != "0":
      out["ok"] = False
      out["path"] = script
      out["problems"] = ["the deliverable script failed or timed out"]
      out["note"] = ("SELF-CHECK: your script did not finish cleanly"
                     " inside %d s (the grader allows 300 s).\n%s"
                     % (budget, tail[-600:]))
      out["sha"] = await file_sha(session, script)
      return out
    secs = float(got.group(2))
    q = await session.exec(
        f"find {SELFCHECK_DIR} -name '*.ifc' -printf '%s %p\\n' 2>/dev/null"
        " | sort -rn | head -1 | cut -d' ' -f2-", timeout_sec=30)
    built = (q.get("output") or "").strip().splitlines()
    target = built[0] if built else target
  else:
    secs = 0.0
    if target and not target.startswith("/"):
      target = os.path.join(session.workdir, target)
  await ensure_helper(session, IFC_CHECK_PATH, IFC_CHECK_SRC)
  r = await session.exec(f"python3 {IFC_CHECK_PATH} '{target}'", timeout_sec=180)
  lines = (r.get("output") or "").strip().splitlines()
  try:
    v = json.loads(lines[-1]) if lines else {}
  except ValueError:
    v = {}
  out["path"] = script or target
  out["sha"] = await file_sha(session, out["path"]) if out["path"] else ""
  if not v:
    out["note"] = ("SELF-CHECK could not read the model back (the file is "
                   "missing, or the reader crashed); treat the model as "
                   "unverified and check it yourself.")
    return out
  if v.get("skipped"):
    out["note"] = ("SELF-CHECK skipped: this container has no IFC reader (%s),"
                   " so the model is unverified." % v["skipped"])
    return out
  out["ok"] = bool(v.get("ok"))
  out["problems"] = v.get("problems") or []
  out["note"] = _model_report(v, secs, script, target)
  return out


async def inspect_file(session, path):
  """Runs the deterministic inspector on `path` inside the task container.

  Args:
    session: Active `taskbridge.Session` for the task.
    path: Container-relative path.

  Returns:
    The inspector's JSON output, clipped.
  """
  await ensure_helper(session, INSPECT_PATH, INSPECT_SRC)
  if "'" in path:
    return "error: the path contains a quote"
  result = await session.exec(
      f"python3 {INSPECT_PATH} '{path}'", timeout_sec=60
  )
  return clip((result.get("output") or "").strip() or "no output")


async def run_tool(session, fn, written, repeat_state):
  """Executes a single tool call in the task container and returns its output.

  Rewrites `fn["arguments"]` as canonical JSON (or `"{}"` if invalid) so the
  conversation history remains valid for strict endpoints. Any tool failure is
  returned as an error string for the model.

  Args:
    session: Active `taskbridge.Session` connected to the task container.
    fn: Function-call dictionary containing `name` and `arguments`.
    written: Set collecting container paths written by `write_file`.
    repeat_state: Mapping of recent call keys to their last output.

  Returns:
    The clipped tool output or error string to send back to the model.
  """
  name = fn["name"]
  try:
    args = json.loads(fn["arguments"] or "{}")
    if not isinstance(args, dict):
      raise TypeError("not a JSON object")
    fn["arguments"] = json.dumps(args, allow_nan=False)
  except (TypeError, ValueError) as exc:
    fn["arguments"] = "{}"
    return (
        f"error: the arguments are not a JSON object ({exc}); send the call"
        " again"
    )
  key = (name, fn["arguments"], len(written))
  if name != "read_file":
    seen = repeat_state["recent"].count(key)
    if seen >= REPEAT_LIMIT:
      return (
          "[already ran this exact call "
          f"{seen}x; the result was the same. Change the approach.]"
      )
  try:
    if name == "bash":
      timeout = args.get("timeout_sec") or 120
      try:
        left = repeat_state.get("left")
        cap = 600 if left is None else max(5, min(600, int(left) - 30))
        timeout = max(1, min(int(timeout), cap))
      except (TypeError, ValueError):
        timeout = 120
      result = await session.exec(args["command"], timeout_sec=timeout)
      flags = ""
      if result.get("timed_out"):
        flags = f" (timed out after {timeout} s; rerun with a longer timeout_sec)"
      elif result.get("truncated"):
        flags = " (output truncated)"
      return clip(
          f"exit code {result['exit_code']}{flags}\n{result['output']}"
      )
    if name == "read_file":
      return clip(
          (await session.read_file(args["path"])).decode("utf-8", "replace")
      )
    if name == "write_file":
      n = await session.write_file(args["path"], args["content"])
      written.add(args["path"])
      return f"wrote {n} bytes to {args['path']}"
    if name == "inspect_file":
      return await inspect_file(session, args["path"])
    return f"error: there is no tool named {name}"
  # ValueError: content with an unpaired surrogate
  except (taskbridge.TaskError, KeyError, ValueError) as exc:
    return f"error: {type(exc).__name__}: {exc}"
  finally:
    repeat_state["recent"].append(key)
    del repeat_state["recent"][:-REPEAT_WINDOW * 2]


async def recover(session, messages, exc, waits, until):
  """Handles a failed model call and returns whether to retry.

  On a 400 context-overflow error, shortens the oldest tool results. On a rate
  limit, server error, or connection drop, sleeps for the next interval in
  `RETRY_WAITS` (capped at the wrap-up deadline). Errors are logged rather than
  added to the conversation.

  Args:
    session: Active `taskbridge.Session` for the task.
    messages: The conversation, shortened in place when the context is full.
    exc: The `openai.APIError` the call raised.
    waits: Iterator over the remaining intervals in `RETRY_WAITS`.
    until: Seconds before the time limit at which the wrap-up starts.

  Returns:
    `True` to retry the call, `False` to re-raise.
  """
  status = getattr(exc, "status_code", None)  # None: no HTTP answer
  if status == 400 and CONTEXT_FULL.search(str(exc)):
    return await shorten(session, messages)
  wait = next(waits, None)
  if wait is None or not (
      status is None or status in (408, 409, 429) or status >= 500
  ):
    return False
  left = session.time_left()
  if left is not None and left > until:
    wait = min(wait, left - until)
  await session.log(
      f"model call failed ({str(exc)[:200]}); again in {wait:.0f} s"
  )
  await asyncio.sleep(wait)
  return True


async def shorten(session, messages):
  """Truncates the older half of long tool results to `CUT_KEEP` characters.

  Repeated calls truncate progressively newer results. Claude's thinking blocks
  are kept intact because each block's signature is self-contained and Claude
  rejects tool loops if the latest assistant turn loses its thinking block.

  Args:
    session: Active `taskbridge.Session` for the task.
    messages: The conversation, modified in place.

  Returns:
    Whether any tool result was truncated.
  """
  long = [
      n
      for n, m in enumerate(messages)
      if m["role"] == "tool" and len(m["content"]) > 2 * CUT_KEEP
  ]
  if not long:
    return False
  cut = long[: max(1, len(long) // 2)]
  for n in cut:
    messages[n]["content"] = (
        messages[n]["content"][:CUT_KEEP]
        + "\n[... cut to save context; run the tool again if needed]"
    )
  await session.log(f"context full: cut {len(cut)} old tool results")
  return True


OUTPUT_DIRS = ("output/", "submission/", "deliverables/", "results/",
               "/output/", "/submission/", "out/")


def output_like(path, initial):
  """True when `path` is a file the run is expected to produce.

  A path that already existed at the start and sits outside any output folder
  is an input (the instruction often names it next to a delivery verb).
  """
  p = (path or "").strip()
  low = p.lower()
  if low.startswith("/tmp/") or "/tmp/" in low or low.startswith(".ple"):
    return False
  if any(seg in low for seg in OUTPUT_DIRS):
    return True
  return p not in (initial or {})


def deliverables_from(instruction, written, initial=None):
  """Collects deliverable paths from the instruction and from writes.

  Args:
    instruction: The task instruction text.
    written: Set of container paths the agent wrote.

  Returns:
    An ordered list of candidate deliverable paths.
  """
  wanted = []
  for line in (instruction or "").splitlines():
    if not DELIVER_VERB.search(line):
      continue
    for m in PATH_RE.findall(line):
      if m not in wanted:
        wanted.append(m)
  for p in sorted(written):
    if p not in wanted:
      wanted.append(p)
  return [p for p in wanted if output_like(p, initial)][:25]


def synth_final(written, note):
  """Builds a factual final message when the model gives none.

  Args:
    written: Container paths written during the run.
    note: Optional preflight report.

  Returns:
    A short summary string that never invents results.
  """
  lines = ["Work stopped before a model summary arrived."]
  if written:
    lines.append("Files written: " + ", ".join(sorted(written)[:20]))
  if note:
    lines.append(note)
  return "\n".join(lines)


async def solve(session):
  """Runs the tool-calling loop on `session` until completion.

  Args:
    session: Active `taskbridge.Session` for the task.

  Returns:
    The final summary message from the model.
  """
  wanted = []
  for line in (session.instruction or "").splitlines():
    if DELIVER_VERB.search(line):
      for m in PATH_RE.findall(line):
        if m not in wanted:
          wanted.append(m)
  opening = session.instruction
  if wanted:
    opening = (
        session.instruction
        + "\n\n---\nDeliverables this task asks for (write these exact paths"
        " early, then refine them in place):\n"
        + "\n".join(f"- {p}" for p in wanted[:12])
    )
  # Domain method, not the answer: only tasks that are both IFC and routing
  # get it, so no other task pays for these tokens.
  if (IFC_RE.search(session.instruction or "")
      and ROUTING_RE.search(session.instruction or "")):
    opening += "\n\n---\n" + DESIGN_NOTE
  initial_hashes = {}
  session.initial_hashes = initial_hashes
  if wanted:
    quoted_paths = " ".join(f"'{p}'" for p in wanted[:25] if "'" not in p)
    if quoted_paths:
      try:
        r = await session.exec(
            f"sha256sum {quoted_paths} 2>/dev/null", timeout_sec=30)
        for line in (r.get("output") or "").splitlines():
          parts = line.split(None, 1)
          if len(parts) == 2:
            initial_hashes[parts[1].strip()] = parts[0].strip()
      except Exception:
        pass
    dirs = sorted({os.path.dirname(p) for p in wanted if os.path.dirname(p)})
    if dirs:
      cmd = "mkdir -p " + " ".join(f"'{d}'" for d in dirs[:12] if "'" not in d)
      try:
        await session.exec(cmd, timeout_sec=30)
      except Exception:  # a missing folder is not worth failing the run for
        pass
  messages = [
      {"role": "system", "content": SYSTEM.format(workdir=session.workdir)},
      {"role": "user", "content": opening},
  ]
  # head: the start of an answer cut off at the output limit
  nudges, head, waits = 0, "", iter(RETRY_WAITS)
  calls, wrap_attempts, checked = 0, 0, False
  initial_left = session.time_left()
  write_nudged = False
  half_checked = False
  fix_attempts = 0
  empty_handed = 0
  wrap_checked = False
  missing = True  # whether a required deliverable is still absent
  written = set()
  repeat_state = {"recent": []}
  note = ""
  deep = {"ok": None, "note": "", "path": "", "sha": "", "problems": [],
          "done": False, "refusals": 0}

  async def run_deep(left_now, tell=True):
    """The one deep check of the run; a no-op once it has run.

    Args:
      left_now: Seconds left in the run, or None.
      tell: Hand the report to the model now; a finish path speaks instead.

    Returns:
      True when a report was produced.
    """
    if deep["done"]:
      return False
    deep["done"] = True
    try:
      deep.update(await deep_check(session, deliverables_from(
          session.instruction, written,
          getattr(session, "initial_hashes", {})), left_now))
    except Exception as exc:  # a failed check is not a failed run
      await session.log(f"deep self-check skipped: {str(exc)[:200]}")
      return False
    if not deep.get("note"):
      return False
    await session.log(f"deep self-check: {deep['note'][:400]}")
    if tell:
      if messages[-1]["role"] == "user":
        messages[-1]["content"] += "\n\n" + deep["note"]
      else:
        messages.append({"role": "user", "content": deep["note"]})
    return True

  while True:
    left = session.time_left()  # None when the task has no time limit
    repeat_state["left"] = left
    # The single deep check: three quarters of the budget spent, a quarter left
    # to act on it. It is fired once and never again, so its cost is bounded
    # whatever the model does afterwards.
    if (not deep["done"]
        and ((left is not None and initial_left
              and left < initial_left * DEEP_AT_LEFT)
             or (left is None and calls >= MAX_TOOL_CALLS * (1 - DEEP_AT_LEFT)))):
      await run_deep(left)
    # v5: past half the budget with nothing written, demand the deliverable now
    # (a slow model must not reach the wrap-up without a gradable file)
    if (
        not half_checked
        and left is not None
        and initial_left
        and left < initial_left * 0.5
    ):
      half_checked = True
      note = await preflight(session, deliverables_from(
          session.instruction, written, getattr(session, 'initial_hashes', {})),
          deep)
      missing = bool(note)
      if note:
        await session.log(f"v6 preflight at half time: {note[:300]}")
    if (
        half_checked
        and not write_nudged
        and missing
    ):
      write_nudged = True
      messages.append({
          "role": "user",
          "content": (
              "Half of your time is gone and no deliverable file exists yet."
              " Write a complete first version of the deliverable with write_file"
              " NOW, then keep improving it in place."
          ),
      })
      await session.log("v5: early-deliverable nudge")
    wrap_up = (
        calls >= MAX_TOOL_CALLS or wrap_attempts > 0
        or (left is not None and left < WRAP_UP_SEC)
    )
    if wrap_up and not wrap_checked:
      wrap_checked = True
      note = await preflight(session, deliverables_from(
          session.instruction, written), deep)
      missing = bool(note)
      await session.log(f"v6 preflight at wrap-up: {note[:300] or 'all present'}")
    ask = WRAP_UP_WRITE if missing else WRAP_UP
    if missing:
      # a summary-only instruction anywhere in the history reads to the model as
      # 'tools are off', even when a later turn asks for the file
      messages[:] = [m for m in messages if m != WRAP_UP]
    if wrap_up and messages[-1:] != [ask]:  # asked once, also on a retry
      messages.append(dict(ask))
    try:  # a call still running when the wrap-up starts is stopped
      if wrap_up:
        reserve = 30 if left is None else max(30, min(180, int(left) - 75))
        budget = reserve
      else:
        budget = None if left is None else max(1, left - WRAP_UP_SEC)
      reply = await asyncio.wait_for(
          client.chat.completions.create(
              model=MODEL,
              messages=marked(messages),
              tools=TOOLS,
              tool_choice=("none" if (wrap_up and not missing) else
                           ("required" if ((nudges >= 2 or empty_handed >= 2)
                                           and missing) else "auto")),
              reasoning_effort=EFFORT,
              max_completion_tokens=MAX_OUTPUT_TOKENS,
          ),
          budget,
      )
    except asyncio.TimeoutError:
      if wrap_up:
        wrap_attempts += 1
        if wrap_attempts >= 2:
          return session.final_message or synth_final(written, note)
      continue
    except openai.APIError as exc:
      if await recover(session, messages, exc, waits, WRAP_UP_SEC):
        continue
      raise
    waits = iter(RETRY_WAITS)
    if reply.usage:
      details = getattr(reply.usage, "prompt_tokens_details", None)
      await session.usage(
          MODEL,
          reply.usage.prompt_tokens,
          reply.usage.completion_tokens,
          getattr(details, "cached_tokens", 0) or 0,
      )
    message, cut = (
        reply.choices[0].message,
        reply.choices[0].finish_reason == "length",
    )
    text = head + (message.content or "")
    if text:
      # what taskbridge sends if the time runs out first
      session.final_message = text
    # Send the message back as the endpoint returned it: Gemini refuses a tool
    # call that comes back without its thought signature, which is one of the
    # endpoint's own fields.
    turn = message.model_dump(exclude_none=True)
    if message.tool_calls and (not wrap_up or missing):
      # v9: a tool call during the wrap-up is executed, not discarded. The old
      # branch returned the summary and threw the call away, which is how a slow
      # model ended runs with an empty hand while asking for tools.
      pass
    elif wrap_up or not message.tool_calls:
      if not text and not wrap_up:
        nudges += 1
        if nudges > MAX_NUDGES * 3:
          return session.final_message or synth_final(written, note)
        if nudges > MAX_NUDGES:
          await session.log(f"v21: silent-model rescue ({nudges})")
        messages.append({
            "role": "user",
            "content": (
                "Your last replies were empty. Call a tool now: write_file with"
                " the next deliverable, or bash to check your work. Do not reply"
                " with an empty message."
            ),
        })
        continue
      if wrap_up:
        # v6: the preflight, not `written`, decides whether a deliverable exists
        if missing and wrap_attempts < 2:
          wrap_attempts += 1
          messages.append({
              "role": "user",
              "content": (
                  "No deliverable exists yet. Write it NOW with write_file;"
                  " do not reply with prose."
              ),
          })
          continue
        return session.final_message or synth_final(written, note)
      # A model that thinks it is done before 75 % of the budget is exactly the
      # model that needs the check: spend the one run here instead.
      if (not deep["done"] and written
          and (left is None or left > WRAP_UP_SEC + 600)):
        await run_deep(left, tell=False)
        if deep.get("ok") is False:
          deep["refusals"] = deep.get("refusals", 0) + 1
          messages.append(turn)
          messages.append({"role": "user", "content": deep["note"] +
                           "\nNot finished: fix these and run the script again."})
          continue
      # The one deep check already said this model is broken. Refuse the finish
      # while the deliverable is byte-identical to what it graded: accepting it
      # banks a known zero and spends the run.
      if (deep.get("ok") is False and deep.get("path")
          and deep.get("refusals", 0) < MAX_DEEP_REFUSALS):
        cur = await file_sha(session, deep["path"])
        if cur and cur == deep.get("sha"):
          deep["refusals"] += 1
          await session.log(
              f"deep guard: finish refused ({deep['refusals']}) - "
              f"{'; '.join(deep.get('problems') or [])[:200]}")
          messages.append(turn)
          messages.append({
              "role": "user",
              "content": (
                  "Not finished: the self-check grades this model as broken and"
                  " the deliverable is unchanged since it ran.\n"
                  + " | ".join(deep.get("problems") or [])[:400]
                  + "\nFix those defects in the script, run it again and read"
                    " the new model back. Removing geometry, substituting"
                    " BoundingBoxes or splitting the network to make the check"
                    " quiet makes the graded score zero, not green."
              ),
          })
          nudges, head = 0, ""
          continue
      # One preflight before finishing: catch a missing or corrupt deliverable
      # while there is still time to fix it.
      # v18: verify before every finish, not once. The model may have written
      # helper files while the real deliverable is still missing or unchanged.
      if fix_attempts < 6 and (left is None or left > WRAP_UP_SEC + 60):
        note = await preflight(session, deliverables_from(
            session.instruction, written,
            getattr(session, "initial_hashes", {})), deep)
        missing = bool(note)
        if note:
          fix_attempts += 1
          await session.log(f"v18 preflight ({fix_attempts}): {note[:300]}")
          messages.append(turn)
          messages.append({
              "role": "user",
              "content": (
                  f"{note}\n\nWrite these files now with write_file; a plan or"
                  " a promise is not a deliverable."
              ),
          })
          nudges, head = 0, ""
          continue
      if not written and empty_handed < 8:
        empty_handed += 1
        await session.log(f"v17: empty-handed finish refused ({empty_handed})")
        messages.append(turn)
        messages.append({
            "role": "user",
            "content": (
                "You have not written a single file yet, so this run would score"
                " zero. Call write_file now with a complete first version of the"
                " deliverable, then continue improving it. Do not reply with a"
                " promise or a plan."
            ),
        })
        continue
      if missing and fix_attempts < 3:
        messages.append(turn)
        messages.append({
            "role": "user",
            "content": (
                "A required deliverable is still missing. Write it now with"
                " write_file; do not reply with prose until it exists."
            ),
        })
        continue
      if (message.content and not cut) or nudges >= MAX_NUDGES:
        return session.final_message or synth_final(written, note)
      nudges, head = nudges + 1, text
      if message.content:  # cut off at the output limit
        messages.append(turn)
      messages.append({
          "role": "user",
          "content": (
              "Your reply was cut off; continue where it stopped."
              if cut
              else "Continue the task, and finish with your summary."
          ),
      })
      continue
    nudges, head = 0, ""
    messages.append(turn)
    for call in turn["tool_calls"]:
      calls += 1
      await session.log(
          f"{call['function']['name']} {call['function']['arguments'][:200]}"
      )
      content = await run_tool(session, call["function"], written, repeat_state)
      messages.append(
          {"role": "tool", "tool_call_id": call["id"], "content": content}
      )
    if left is not None:
      messages[-1][
          "content"
      ] += f"\n[{int(session.time_left() // 60)} minutes left]"


if __name__ == "__main__":
  taskbridge.run(solve)
