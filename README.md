# Supply Chain Optimization Copilot

**Supply Chain Scenario Simulator** finds the lowest-cost production and shipment plan for a supply chain and shows what changes after a disruption. The included **Original Network** spans **92 sites and 11 products**. Use the Streamlit workspace to review changes and compare plans, or reproduce the same results from the command line.

![Streamlit comparison of the Original Network baseline and scenario. The F61 to CZ3 route is highlighted in both maps. The selected route shows P7 on M2 in the baseline and on M1 in the scenario.](assets/screenshots/original-network-comparison.jpg)

*Baseline on the left, scenario on the right. Amber marks the route whose shipping mode changed, and the red × marks the closed option.*

## What happens when a shipping option closes?

Close the **M2** shipping option for product **P7** from **F61** to **CZ3**. The reoptimized network still meets all customer demand. The same **377,842 units** of P7 move from M2 to M1 on that route.

| Metric | Baseline | Scenario |
| --- | ---: | ---: |
| Total cost | 54,922,796.89 | 54,929,401.32 |
| F61 → CZ3 · P7 shipped on M2 | 377,842 units | 0 units |
| F61 → CZ3 · P7 shipped on M1 | 0 units | 377,842 units |

Transportation accounts for the full increase of **6,604.43** in the dataset’s cost units, about **0.0120%** of the baseline total.

![Streamlit cost comparison for the lane closure. Total cost rises by 6,604.43, entirely from transportation. Production, warehouse handling, and fixed operations costs stay flat.](assets/screenshots/original-network-cost-impact.jpg)

## Quick start

Requires Python 3.11 or later. The Original Network and its reference outputs are included in the repository.

```bash
git clone https://github.com/changrunfu/supply-chain-optimization-copilot.git
cd supply-chain-optimization-copilot
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[ui]'
python -m streamlit run streamlit_app.py --server.address 127.0.0.1
```

The app solves the baseline on startup. Select a site or shipment line to see its quantities, or open **Network data** to look up IDs and browse shipments, demand, and production.

Run the same closure with HiGHS from the repository root. This command requires no API key and writes the full comparison to `reports/scenario.json`.

```bash
python run.py scenario examples/original_lane_closure.json --data "data/original_supply_chain_data"
```

### Optional setup

- **Natural-language scenarios.** Copy `.env.example` to `.env` and set `DEEPSEEK_API_KEY`. Enter a request in Streamlit, select **Preview changes**, review the English interpretation and structured edits, then select **Run scenario**. The optional English explanation uses a separate API call.
- **Gurobi.** Install with `python -m pip install -e '.[ui,gurobi]'`, configure a license that supports the full model, then select Gurobi in the app. HiGHS is the default.

## How it works

```mermaid
flowchart LR
    A["Original Network CSVs"] --> B["Validated network"]
    B --> F["HiGHS or Gurobi"]
    C["Natural-language request"] --> D["DeepSeek parses intent"]
    D --> E["Validate and preview edits"]
    E -->|User confirms| I["Apply validated edits"]
    J["Scenario JSON"] --> I
    B --> I
    I --> F
    F --> G["Feasibility, costs, and flows"]
    G --> H["Baseline and scenario comparison"]
```

The model is a static, multi-product linear program. It chooses production quantities and shipment volumes while enforcing customer demand, flow conservation, and business flow rules. Scenario edits cover customer demand, freight rates, lane closures, flow-rule bounds, production costs, and production limits. The solver computes feasibility and quantities. DeepSeek translates requests into parameters and can summarize the computed results. See the [model specification](docs/model.md) for equations and assumptions.

## Validation

The original reference total is **54,925,271.00**. The reconstructed baseline is **2,474.11 lower** because of a transportation-cost difference. The CLI reports this difference explicitly when running the baseline reference comparison.

```bash
python run.py solve --data "data/original_supply_chain_data"
python -m unittest discover -s tests -v
```

GitHub Actions runs the test suite, the Original Network baseline, and the lane-closure case. [View workflow runs](https://github.com/changrunfu/supply-chain-optimization-copilot/actions/workflows/ci.yml).
