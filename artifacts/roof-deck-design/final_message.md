The complete, verified roof deck design deliverable for **DC-2 Helena Data Centre — Building A** is written and packaged at:

- `/filesystem/final_batch4__structural_task7_roof_deck_design__blind/output/submission.zip` (34,846 bytes)
- `/filesystem/output/submission.zip` (34,846 bytes)
- `/filesystem/filesystem/final_batch4__structural_task7_roof_deck_design__blind/output/submission.zip` (34,846 bytes)

### Key Design Summary (inside `submission.zip`)
- **`deck_design.xlsx`**: 3 zones (`Z1`, `Z2`, `Z3`), 14 non-overlapping 6 ft-module rectangles covering all 1,172 active cells (42,192 sf net of `RO-1`, `RO-2`, `RO-3`), 2 stocked gages (`18` and `22`), 3 attachment patterns, zero formulas:
  - `Z1` (`18 ga`, `36/9`, `SCREW-10`, `ns=4`, `8,640 sf`, 2 rects): governs `S08` (`967.1 / 1,039.5 plf`, `D/C = 0.930`), satisfies Corner Zone 3 uplift (`101.2 psf`).
  - `Z2` (`22 ga`, `36/9`, `BP`, `ns=4`, `15,768 sf`, 4 rects): governs `S04` (`103.51 / 106.45 psf`, `D/C = 0.972`), keeps the south perimeter compliant (`G' = 17.6 kip/in`) to satisfy the `58.0 kip` collector splice limit.
  - `Z3` (`18 ga`, `36/7`, `SCREW-10`, `ns=3`, `17,784 sf`, 8 rects): governs `S02` (`160.94 / 176.87 psf`, `D/C = 0.910`).
  - Lateral FE (`S05`–`S08`, `S10`): `DIAPHRAGM_CLASS = SEMI-RIGID`, max deflection `1.422 in <= 1.60 in`, max chord `30.89 kip <= 38.0 kip`, max amplified collector `56.89 kip <= 58.0 kip` (`FPX_KIP = 195.43`, `W_SEISMIC_PSF = 26.73`).
  - Installed cost per `Cost_Plan_CP-RD-2026`: **$217,576.36**.
- **`roof_deck_plan.dxf`**: Grid-coordinate plan in feet (`$INSUNITS = 2`) with 14 closed `LWPOLYLINE` zone rectangles on `S-DECK-ZONE`, 14 interior `TEXT` labels on `S-DECK-TEXT`, roof framing on `S-FRAMING`, and framed openings on `S-OPENING`.
- **`constraint_register.xlsx`**: 107 verified, atomic single-document/single-clause rows on sheet `Register` with zero superseded citations and zero audit warnings.
- **`design_basis.md`**: Full narrative covering document precedence, snow/drift/wind/seismic bases, in-plane FE modeling and diaphragm classification, and zoning/cost optimization.