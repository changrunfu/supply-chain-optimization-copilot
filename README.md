# Supply Chain Optimization Copilot

**Supply Chain Scenario Simulator** optimizes production and shipment plans for the bundled Original Network and compares what-if changes. The project provides a Streamlit workspace, a Python CLI, and one continuous linear program for both HiGHS and Gurobi. DeepSeek interprets natural-language requests, while the solver computes feasibility, costs, and flows.

## Run the Streamlit workspace

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[ui]'
python -m streamlit run streamlit_app.py --server.address 127.0.0.1
```

The workspace uses the bundled Original Network in `data/原始提供的数据`. The dataset has 92 sites and 11 products, with 11 input CSVs, a reference map, and reference solver outputs. It solves the baseline on entry with the selected solver. HiGHS is the default. Gurobi requires the optional `gurobi` dependency and an active license. The map shows every site and positive shipment route. The Network Data tabs list baseline shipments, sites, demand, eligible production and editable scenario targets. Product and shipping mode filters apply to the shipment table. The basemap uses source coordinates and [Natural Earth public-domain outlines](https://www.naturalearthdata.com/downloads/110m-cultural-vectors/110m-admin-0-countries/) stored locally.

**Preview changes** sends the request to DeepSeek and validates the returned edits. The Streamlit interface presents the interpretation, clarification questions, and explanations in English. Review the restatement and exact edits, or answer the clarification question if a required detail is missing. **Run scenario** solves locally. The optional English explanation is a separate API call.

Results show whether demand can be met, then compare Baseline and Scenario maps at the same 16:9 aspect ratio, map extent and line-width scale. Wide screens show the maps side by side and narrow screens stack them. Amber marks changed shipment quantities and a red × marks a closure. Select a site or shipment line to see its details. Each map has a PNG download. Tables align changes by route, product and mode or by production facility and product. The JSON report includes the full baseline and scenario. Infeasible cases also display diagnostics.

## Reproduce an Original Network scenario

With the virtual environment activated, run these from the repository root:

```bash
python run.py inspect --data "data/原始提供的数据"
python run.py solve --data "data/原始提供的数据"
python run.py scenario examples/original_lane_closure.json --data "data/原始提供的数据"
```

The baseline minimum cost is **54,922,796.89**. Closing the M2 option for P7 from F61 to CZ3 preserves full service. The **377,842 units** move to mode M1 and total cost increases by **6,604.43** in the source cost units. This JSON scenario runs without an API key.

## Ask DeepSeek in natural language

Copy `.env.example` to `.env` in the repository root and set `DEEPSEEK_API_KEY`.
The key name shown in the DeepSeek console is a label for your credential.
`DEEPSEEK_MODEL` is a separate model ID; the default is `deepseek-flash`.
Existing environment variables take precedence over this file.
The client uses Python's standard library and the official HTTPS endpoint.

```bash
.venv/bin/python run.py api-check
.venv/bin/python run.py ask "把 F61 到 CZ3 运 P7 的 M2 关闭，看看能否继续供货" --data "data/原始提供的数据"
```

`api-check` makes one small API request. `ask` usually makes two calls:
one to translate the request to a validated scenario and one to explain computed
results. Clarification responses return a question before solving. Each request
starts from the CSV baseline. Include all combined edits in the same request.
Use `--parse-only` to inspect the validated scenario before solving, or
`--no-explanation` to get local solver results after only the parsing call.
The parsed plan's `scenario` object can also be saved separately and passed to
the existing `scenario` command.

Parsing sends your question, demand records, transport identifiers, production
eligibility and flow rules to DeepSeek. Explanation sends the requested changes,
computed costs, diagnostics and up to 30 changed flow/production records per group.
Reports are saved under `reports/`, including model ID and token usage.
An explanation error preserves the numerical report. The command prints an
English cost summary directly from solver results. Numeric percentages in the
generated explanation are checked against the total cost change at their stated
precision; a mismatch suppresses the generated explanation and records an error.
Other claims in generated explanations should be checked against the saved solver figures.

The `.env` file and reports are excluded from Git. API calls use your DeepSeek
account balance. Model IDs and JSON output follow the
[official quickstart](https://api-docs.deepseek.com/) and
[JSON output guide](https://api-docs.deepseek.com/guides/json_mode).

## Architecture

```mermaid
flowchart LR
    A[CSV inputs] --> B[Validate and normalize]
    B --> C[Solver-independent model]
    C --> D[HiGHS or Gurobi]
    D --> E[Feasibility check and cost breakdown]
    F[Validated JSON scenario] --> G[Apply parameter edits to a copy]
    B --> G
    G --> C
    E --> H[Baseline and scenario comparison]
```

- `data.py`: reads the eleven input tables, checks relationships, and imports known ZIP members.
- `model.py`: constructs the mathematical model and separates solver-specific code from business rules.
- `scenarios.py`: validates allowed parameter edits and preserves the baseline data.
- `cli.py`: runs data inspection, baseline/reference comparison, and scenario comparison.
- `tests/`: independently calculated economic outcomes, invalid requests, and infeasible cases.

See [the model specification](docs/model.md) for equations, accounting assumptions, and current limits. See [the development roadmap](docs/roadmap.md) for the remaining portfolio milestones.

## Supported scenario contract

```json
{
  "name": "Increase CZ3 demand for P7 by 10 percent",
  "changes": [
    {
      "type": "adjust_demand",
      "customer": "CZ3",
      "product": "P7",
      "multiplier": 1.1
    }
  ]
}
```

Each scenario has a name and an ordered list of changes. Exactly one numeric field is required when alternatives are shown.

| Decision | Operation | Required fields | Meaning |
| --- | --- | --- | --- |
| Demand | `adjust_demand` | `customer`, `product`, one of `value`, `delta`, `multiplier` | Set units, add signed units, or scale demand for an existing record. |
| Freight rate | `freight_multiplier` | `origin`, `destination`, `multiplier` | Scale unit transportation cost. Optional `product` and `mode` narrow the selection. |
| Lane availability | `close_lane` | `origin`, `destination` | Close all matching transport options. Optional `product` and `mode` narrow the selection. |
| Flow rule | `set_rule_rhs` | `rule`, `rhs` | Set the quantity for a named rule, preserving its direction, selection and Min/Max/Equal sense. |
| Production cost | `production_cost_multiplier` | `site`, `product`, `multiplier` | Scale unit production cost at an eligible source. |
| Production limit | `set_production_limit` | `site`, `product`, `limit` | Set an absolute unit cap. Zero suspends this site-product for the modeled period. |

Existing `demand_multiplier` requests keep their original multiplier semantics. Setting a minimum flow to zero removes the minimum obligation. Use `close_lane` to prohibit shipments. Each change is applied to the scenario copy in list order. Targets must exist, quantities must remain nonnegative, and numeric inputs must be finite.

### Checking outages and alternatives

```bash
python run.py screen-outages --data "data/原始提供的数据" --output reports/original-outages.json
```

The outage screen solves the full model for each individual arc closure and each eligible site-product suspension, with all customer demands and flow rules enforced. Each record includes the exact change to replay, baseline units, solver status and optimal cost change when available. Baseline units follow the flow report's reporting threshold of 1e-7 units. Candidates marked optimal can be disabled **individually**. Pass multiple changes in a single scenario to verify a joint outage.

An infeasible scenario or screen entry includes unreachable customer-product demands, provable aggregate production shortfalls, and positive flow rules with all matching lanes closed. The diagnostic also checks the edited network with the flow rules removed and a zero objective. An optimal `demand_only_status` means all demand can still be served under the edited transport and production limits, but the full set of business rules prevents a solution. Infeasible means the physical network or production bounds already preclude full service. Other solver statuses are inconclusive. The listed obstructions can be partial. Cost comparisons require two optimal solutions.

## Gurobi

HiGHS, through SciPy, is the default and can run the Original Network without a commercial solver license. Gurobi is an explicit alternative:

```bash
python -m pip install -e '.[gurobi]'
python run.py solve --data "data/原始提供的数据" --solver gurobi
```

The full imported network has 2,394 variables and exceeds the 2,000-variable limit of the bundled restricted Gurobi license. It requires an appropriate license when using Gurobi. The program does not silently change solvers when a Gurobi run fails. Licensing details: [Gurobi documentation](https://support.gurobi.com/hc/en-us/articles/360051597492-How-do-I-resolve-a-Model-too-large-for-size-limited-Gurobi-license-error).

## Local source-data workflow

```bash
python run.py import-zip /absolute/path/to/AnonymousModel.zip
python run.py inspect --data data/private/anonymous
python run.py solve --data data/private/anonymous --output reports/anonymous-baseline.json
```

`data/private/` and `reports/` are excluded from Git. The repository already includes the Original Network datasets used in the walkthrough. ZIP import copies a fixed list of data filenames, without extracting arbitrary archive entries.

Reference comparison checks total, production, transportation, warehouse handling, and fixed operating costs separately. The reconstructed baseline is **2,474.11** below the reference total of **54,925,271.00**. The reported difference comes from transportation costs. The reference check records `matches: false`.

## Validation

```bash
python -m unittest discover -s tests -v
```

Tests cover hand-calculated costs, the marginal cost of demand, rerouting, signed cost coefficients, preservation of minimum-flow rules during disruption, infeasible demand, duplicate/missing data, and rejection of unsupported edits. The optional Gurobi test runs when its dependency is installed. Synthetic fixtures in `data/demo/` support hand-calculated unit tests. GitHub Actions also runs the Original Network baseline and documented lane-closure scenario with HiGHS.
