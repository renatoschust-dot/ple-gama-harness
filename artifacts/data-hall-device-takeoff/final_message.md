All deliverable files are written, verified, and identical across all target paths:

- `/filesystem/final_batch4__electrical_task17_ec_0205_d100__blind/output/submission.zip` (SHA-256: `9e9bd5f33365491e013571dfc52899829c37f4e93a4ef7893a02be58e164453c`)
- `/filesystem/output/submission.zip` (identical copy)
- `/filesystem/filesystem/final_batch4__electrical_task17_ec_0205_d100__blind/output/submission.zip` (identical copy)
- `/filesystem/task.md` (5,660 bytes)

### Summary of `submission.zip`
- **`takeoff.csv`**: **242 total devices** across 15 active type marks (`R1=51`, `R2=8`, `R3=8`, `R4=6`, `R5=32`, `R6=4`, `R7=6`, `R8=0`, `J1=38`, `P1=7`, `F1=12`, `F2=4`, `F3=3`, `F4=6`, `F5=30`, `F6=0`, `D1=27`), reflecting Addendum No. 02 (2026-08-07) in grid bay `A1` on `E-201` (`-4 R1`, `+2 R2`), all 14 enlarged plans (`E-231`–`E-233`), and all 46 keyed-note devices (`8 F1` N/S column bays + `4 F1` exit doors + `28 R5` CRAH units on `M-101` Rev 2 + `6 R7` PDUs).
- **`locations.csv`**: 140 aggregated `(sheet, type_mark, grid_bay, condition, count)` rows reconciled 100% against `takeoff.csv` and `bom.csv`.
- **`bom.csv`**: 84 attribution rows + 17 `(PURCHASE)`/`(STOCK)` rows (5% spare stock rounded up to whole cartons), priced at each item's own required-quantity band rate from `product_data/price_list_2026Q2.md`:
  - **Basket Total (Work Required — Attribution Rows): `$17,995.21`**
  - **Purchase Reference Total (with 5% Spare Stock & Whole Cartons): `$21,168.10`**
- **`register.csv`**: All 23 criteria clauses (`E-01`–`E-22`, including `E-04b`) satisfied against governing non-superseded documents.
- **`basis.md`**: Full counting conventions (`C1`–`C9`), per-sheet provenance, governing revision hierarchy (`ADD-02` over Rev 2), the 2 excluded unresolved square-with-diamond symbols (`E-232` PDU-2/7 bay `D1`; `E-233` PDU-6/7 bay `D3`), condition split, permitted assemblies with clauses (including omitted while-in-use extra-duty hood, 300 mm rated-wall box separation, mounting heights per `E-002`/`UFGS 26 20 00` 3.1.10, and Div 23-furnished / Div 26-installed `D1`), spare/carton schedule, and the `$17,995.21` basket total.