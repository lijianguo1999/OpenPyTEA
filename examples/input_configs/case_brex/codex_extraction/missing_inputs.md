# BREX complete routes: evidence and missing inputs

Source: Hu et al., *BREX: A modular process-based platform for techno-economic assessment of battery recycling* (`ssrn-7757180.pdf`). Page numbers refer to the supplied selectable text. **Text only: no figures were inspected.** Nulls and empty collections mean unreported, unresolved across scenarios, or not directly representable; they do not mean zero cost or zero flow.

## Route boundaries and missing configurations

All three families start with end-of-life battery packs and include product recovery and applicable waste-gas and waste-water treatment. Shared treatment costs are counted once. The paper distinguishes two metallurgical routes but splits pyrometallurgy by feed entering thermal treatment. The counts below are candidate combinations, not separate plants or scenarios (pp. 14–16, 18–20).

| Route family | Supported path and source status | Missing inputs for a complete case | Evidence |
|---|---|---|---|
| Pretreatment + hydrometallurgy (24) | Packs → pretreatment → internal black mass → leaching → separation and product recovery, with treatment as required. Ion exchange and chemical precipitation are compared with other choices held fixed. | Selected pretreatment steps and black-mass yield; compatible leaching/separation pairs; treatment needs, product forms, recoveries and prices for each combination. The comparison gives differences, not absolute balances. | pp. 5, 14, 18–20 |
| Direct pyrometallurgy (8) | Packs → direct smelting without black-mass pretreatment. The benchmark without lithium recovery continues to alloy leaching and separation and includes gas and water treatment. Lithium recovery is also discussed. | Complete list of smelting variants, allocation of lithium recovery, alloy/slag partitioning, downstream recovery and waste flows by variant. The benchmark does not define all eight cases. | pp. 5, 11–12, 14, 18–20 |
| Pretreatment + pyrometallurgy (56) | Packs → pretreatment → internal black mass → roasting or carbothermal shock → further recovery and applicable waste treatment. | Selected pretreatment, black-mass composition and yield, compatible thermal and downstream steps, final product and waste balances. The text does not allocate the 56 combinations between the thermal options. | pp. 12–14, 18–20 |

Standalone pretreatment sells black mass; standalone hydrometallurgy buys it. Neither is a complete pack-to-recovery case. In the integrated routes, black mass earns no separate revenue and incurs no separate purchase charge (p. 19). The pretreatment benchmark (p. 8) and sulfuric-acid leaching/solvent-extraction benchmark (p. 11) use different feed bases. They cannot be added without a mass balance or assumed to form one selected route.

## Shared inputs and mapping decisions

| Route | Input | Source status and treatment | Page evidence |
|---|---|---|---|
| All three | Region, chemistry and capacity | China, Europe and the U.S.; LCO, NMC111, NMC532, NMC622, NMC811, NCA and LFP; 1–20 kt/yr in 1 kt/yr steps. These are 420 scenarios, not 420 distinct routes. No single country or region applies to a family. The reference 10 kt/yr is pack feed capacity, not recovered-product output. | pp. 14–16, 19–20 |
| All three | Operating schedule and process class | 7,200 operating hours/year is reported, not a utilization fraction with an explicit denominator. No OpenPyTEA process class is specified. Both fields remain null. | pp. 5, 19 |
| All three | Equipment, sizing and cost basis | BREX uses technology-specific scaling or equipment counts and regional coefficients. No itemized sizes, quantities with unit costs, usable scaling equations, purchase prices or cost years are supplied. Process names are not equipment specifications; all equipment arrays are empty. | pp. 5, 19 |
| All three | Capital and financing | Interest is 10% and lifetime is 10 years, entered for each plant. Fixed capital investment (FCI) includes purchase, installation, supporting facilities, engineering and contingency. Annual capital recovery applies to FCI. Working capital is 15% of FCI, not a scheduled replacement. No dedicated working-capital field is present; individual FCI values, replacement costs/years and an income tax rate are unavailable. | pp. 14, 19–20 |
| All three | Feed, products and revenue | Missing pack compositions and purchase terms, material splits, recovery efficiencies, saleable product identities by combination, annual quantities and unit prices. Product revenue requires both quantity and price. The product maps are empty. | pp. 14, 18–20 |
| All three | Variable costs and environmental treatment | Missing route-specific feed, reagent and utility consumptions and prices, disposal quantities and fees, gas/water treatment loads and shared facility allocations. Variable input maps are empty; aggregate processing costs include annualized capital and are not variable rates. | pp. 11–12, 18–20 |
| All three | Staffing and fixed costs | Regional wage rates, operator counts, staffing schedules, maintenance, overhead factors and formulas for revenue- or cost-dependent charges are not given. Relative labour cost comparisons do not establish hourly wages. | pp. 8, 16, 19–20 |

## Results and figure-dependent unknowns

- **Route comparisons are not equipment or price inputs.** European total investment ranges of $21.8–89.7 million for hydrometallurgy and $27.4–198.1 million for pyrometallurgy are not itemized capital costs. For NMC811 in China at 10 kt/yr, replacing ion exchange with precipitation changes processing cost by about −$34, revenue by −$1,641 and net profit by −$1,607 per tonne of battery. These differences do not identify complete plant inputs (p. 14).
- **Figure limits.** Captions identify the platform links (Fig. 1, pp. 4–5), stream and treatment diagrams (Fig. 2, p. 7), technology codes and cost breakdowns (Figs. 3–4, pp. 11–14), investment/profit distributions and best-case cells (Fig. 5, pp. 15–16), and uncertainty plots (Fig. 6, p. 17). Details visible only in those figures are unknown. The text does not enumerate compatible combinations or identify every scenario winner.
- **Uncertainty is not a route input distribution.** The study uses 1,000 draws of independent uniform multipliers from 0.8 to 1.2 for eight parameter groups, shared across technologies and regions, with a first-order cost approximation for NMC811 at 10 kt/yr. Reference values and full sensitivities are missing. This is not a reported distribution of operator wages or a complete-route Monte Carlo setup (pp. 16–17, 20–21).

All analysis runs, analysis plant selections and automatic outputs are disabled. `active_plant: 0` retains the template's first-record index only. The project records route boundaries, not executable economic estimates.
