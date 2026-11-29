# Municipal DER Witness-Test Package — Filing & Case-Tracking Reconciliation Log (As of 07/14/2025)

- **Primary Deliverable (Word Document):** `/DER_Program/Commissioning/Municipal/Municipal_Witness_Test_Package.docx` (Nextcloud document store; identical copies at `/filesystem/Commissioning/Municipal/Municipal_Witness_Test_Package.docx` and `/filesystem/Municipal_Witness_Test_Package.docx`)
- **Document Control:** `DER-PKG-MUNI-WT-2025-0714` · Rev 0 · As-Of Date: `07/14/2025` (ahead of `08/15/2025` Alleron Municipal League response and `09/10/2025` APUC briefing)
- **Controlling Standards:** `ENG-PRC-014 Rev 3` (eff. `04/30/2025`), `CEL-2025-Q2` (eff. `04/30/2025`, superseding `CEL-2024-Q4`), `DIS-01 Rev 4` (eff. `03/01/2024`), `TCS-02 Rev 1` (eff. `06/01/2021`), `DPS-07 Rev 2` (eff. `09/15/2023`), APUC Electric Tariff Vol. III `§12`.

## Batch Scope & Carriage Matrix (07/14/2025)

| Array | Capacity | Scope (07/14/2025) | Actually Installed Inverter | CEL-2025-Q2 Carriage | Waiver Eligibility (`ENG-PRC-014 §4.1`) | Telemetry (`TCS-02 §5`) | SOC Release Posture (07/14/2025) | OpenProject Ref |
|---|---|---|---|---|---|---|---|---|
| Cravenwood High School (`PXA-2024-0779`) | 860 kW | IN SCOPE | Solmery Power `SM-215K-3P` | **CARRIED** (Inverters Row 6) | Waiver-eligible (SE disposition reserved) | Pending (§5.1–5.4) | Held — no PTO (pending SE waiver & RTU/SCADA) | None |
| Marden Falls WRF | 980 kW | IN SCOPE | Solmery Power `SM-245K-3P` | **CARRIED** (Inverters Row 7) | Waiver-eligible (SE disposition reserved) | Pass (SOC verified) | 07/14: Pending SE signature; **sole array ready for immediate SOC release upon signed SE waiver** | None |
| Darnwick Elementary School | 640 kW | IN SCOPE | Arvexa `PV-750` | **NOT CARRIED** | Ineligible — witness test required (`§3, §4.2`) | Pending (§5.1–5.4) | Doubly blocked (witness test + RTU/SCADA) | **WP #47** (Rel #8 → WP #45) |
| Holcott Public Library | 510 kW | IN SCOPE | Selvix `SV-720` | **NOT CARRIED** (delisted `04/30/2025`; superseded `CEL-2024-Q4` invalid) | Ineligible — witness test required (`§3` Cor. 1, 3–5, `§4.2`) | Pending (E-1, E-2, E-4) | Doubly blocked (witness test + RTU/SCADA) | **WP #48** (Rel #9 → WP #45) |
| Lockmere Middle School (`PXA-2024-0793`) | 720 kW | IN SCOPE | **Selvix `SV-720`** (substituted on site per Wiki Page 12 Comment #15; stale checklist shows `4 × Torvane TE-180K`) | **NOT CARRIED** | Ineligible — witness test required (`§3` Cor. 2, 3, 5, `§4.2`) | Pass pre-sub (`RTU-LKM-171-04`); must re-verify post-sub | Blocked (mandatory witness test + Rev 1 checklist + SCADA re-verify) | **WP #49** (Rel #10 → WP #45) |
| Tresbay Community Center (`PXA-2025-0061`) | 560 kW | **OUT OF SCOPE** (withdrew `07/09/2025` per WP #45) | Vexlar Energy `VX-140C` (withdrawn) | N/A — Out of Scope | Out of Scope | Pending (moot) | Excluded — withdrawn | None |

## Case Tracking Closure Verification
- OpenProject Project `#3` (`DER Program Backlog Review`), Case **WP `#45`**: Batch determination recorded (Activity `#62`), 1:1 agreement verified against linked scheduling work packages **WP `#47`**, **WP `#48`**, and **WP `#49`**, and **WP `#45`** updated to **Closed** (`100%` done).
