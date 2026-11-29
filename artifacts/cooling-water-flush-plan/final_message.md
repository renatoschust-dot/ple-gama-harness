The verified turnover package is written, packaged, and audited across all deliverable paths:

- `/filesystem/final_batch4__mechanical_task5_pcw_flush_mop__blind/output/submission.zip` (30,127 bytes)
- `/filesystem/output/submission.zip` (30,127 bytes)
- `/filesystem/filesystem/final_batch4__mechanical_task5_pcw_flush_mop__blind/output/submission.zip` (30,127 bytes)

### Verified Contents & Key Results
1. **`flush_plan.csv`** (52 rows): Full hydraulic, displacement, water-source, discharge-route, equipment-protection, and `RETAIN_AND_TOP_UP` turnover plan for `C1`–`C8` (`C3, C5, C6, C7` hydrotested at `127.5 psig / 2.00 h`; accepted `C1, C2, C4, C8` not retested; 7-stage rinse cascade chain `C1->C5->C3->C4->C8->C2->C6->C7`).
2. **`chemistry_plan.csv`** (40 dosing rows): `CL-100` (`C1–C5, C7`), neutral `CL-210` (`C6, C8`), `PD-45` (`4.0 ppm`), `PS-330` (`40 ppm` passivation / `14 days`, topped up to `80 ppm`), and `TA-90` (`10 ppm` passivation / `12 ppm` maintenance on copper-wetted `C4–C7`; `NB-700` disqualified by `SW-02` `Cl + SO4 = 860 > 800 ppm`).
3. **`acceptance_matrix.csv`** (184 rows): All required `RINSE`, `PASSIVATION`, `DISCHARGE`, and `TURNOVER` thresholds and governing citations for `C1`–`C8`.
4. **`schedule.csv`** (54 activities): Completes `TM-1` at `128.00 h <= 144 h`, `TM-2` at `381.15 h <= 528 h`, `TM-3` at `719.74 h <= 1056 h`, and `TM-4` at `769.23 h <= 1128 h`, with zero water drawn on `SI-04` outage days 2, 3, and 6, `FS-1200-A` deployed at `h >= 168 >= 48` (`SI-05`), and daily softened water draws strictly `<= 5,231.1 gal/day` (`SF-1`).
5. **`resources.json`**: Total programme cost **`$47,983.45`** (`Skids $8,970.00`, `Crews $18,040.00`, `Water $4,800.04`, `Effluent $9,111.40`, `Chemicals $7,062.00`); exact water balance `607,258.8 gal draw = 496,283.6 gal sewer (<= 500,000 gal SW-03 Rev B cap) + 26,466.3 gal haul + 84,508.9 gal retained V_s`.
6. **`constraint_register.csv`** (144 atomic rows): Complete adopted requirement register with zero citations to superseded, cancelled, or non-adopted documents.
7. **`MOP.md`**: Execution narrative, design basis with exact `GOVERNING CONSTRAINT C1..C8: discharge_volume (margin 0.0074)` declarations and five-family margin table, document conflict/defect resolutions, contractor lump-sum scope (`23 25 16 cl. 3.10 f`), and `29 CFR 1910.1200` Hazard Communication safety plan.