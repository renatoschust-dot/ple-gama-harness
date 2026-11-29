Verified complete deliverables on disk (0 errors, 0 warnings):

- **`/filesystem/dc_structural__foundation_strategy__blind/output/submission.zip`** (41,489 bytes; identical SHA-256 copies at `/filesystem/output/submission.zip` and `/filesystem/filesystem/dc_structural__foundation_strategy__blind/output/submission.zip`)
- **`/filesystem/task.md`** (13,012 bytes)

The archive contains the exact six required files at root:
1. `foundation_geometry.json` — all 6 pads and 36 foundations on the 3-in grid with exact repricing match (`$450,883.55`).
2. `ground_improvement_plan.json` — `ns = 10.0`, `30 in` piers, 2 mobilised rigs (`$80,000.00`), `RIG-1: [CR-P1, CR-P2]`, `RIG-2: [CR-P4, CR-P6]`, 1 modulus test per improved pad.
3. `foundation_schedule.xlsx` — 36 rows of computed values matching `foundation_geometry.json` (0 formulas).
4. `foundation_feasibility_matrix.md` — full per-pad and per-foundation demands, 4-method bearing checks, settlements, angular distortions, `W1` stability checks, and spread-only vs. improved-spread cost comparisons.
5. `constraint_register.xlsx` — 80-row register citing only live data-room documents and explicitly marking cancelled/superseded/non-applicable documents `SET ASIDE`.
6. `design_basis.md` — opening fenced `json` block (`afi_100yr_F_days = 556`, `frost_depth_in = 42`, `rigs_mobilised = 2`, `total_cost_usd = 450883.55`) followed by the full engineering design basis narrative.