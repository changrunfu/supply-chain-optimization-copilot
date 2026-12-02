# Supply Chain Optimization Copilot

A supply-chain optimization project that connects explicit business rules, reproducible solver runs, and validated what-if scenarios. The first milestone is a deterministic foundation; a natural-language interface will build on the same scenario contract.

**Current status:** command-line prototype. Data validation, network-flow optimization, two solver adapters, and structured scenario comparison are implemented. The LLM interface and web app are not implemented yet.

## Try the synthetic demo

Requires Python 3.11 or later.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python run.py inspect
python run.py solve
python run.py scenario examples/demand_increase.json
python run.py scenario examples/lane_closure.json
python run.py scenario examples/infeasible.json
python -m unittest discover -s tests -v
```

The installed `sc-copilot` command also supports these subcommands. Run from the repository root when using the relative data paths above.

The demo is generated independently from the source dataset and contains two factories, one warehouse, two customers, and two products. Its optimum can be checked by hand:

| Cost component | Baseline |
| --- | ---: |
| Production | 720 |
| Transportation | 495 |
| Outbound warehouse handling | 60 |
| Fixed operations | 150 |
| **Total** | **1,425** |

| Scenario | Expected result |
| --- | --- |
| Increase C1/P1 demand by 10% | Optimal total cost 1,462; increase 37 |
| Close W → C1 for P1 | Reroute all demand; optimal total cost 1,555 |
| Close every route to C1/P1 | Infeasible; no fabricated cost comparison |

All demo amounts use generic cost units. Regenerate the CSV fixture with `python data/generate_demo.py`.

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
  "name": "Increase a customer-product demand by 10 percent",
  "changes": [
    {
      "type": "demand_multiplier",
      "customer": "C1",
      "product": "P1",
      "multiplier": 1.1
    }
  ]
}
```

Supported operations:

- `demand_multiplier`: a specific existing customer-product demand record.
- `freight_multiplier`: matching origin/destination lanes, optionally restricted by product and mode.
- `close_lane`: disables matching transport decisions while retaining existing business constraints.

Unknown objects, extra fields, negative multipliers, non-finite numbers, and unsupported operations are rejected. Edits are applied in order. A future LLM must produce this contract and pass the same validation before a solver run.

## Gurobi

HiGHS, through SciPy, is the default so the public example can run without a commercial solver license. Gurobi is an explicit alternative:

```bash
python -m pip install -e '.[gurobi]'
python run.py solve --solver gurobi
```

The full imported network has 2,394 variables and exceeds the 2,000-variable limit of the bundled restricted Gurobi license. It requires an appropriate license when using Gurobi; the small synthetic demo fits the restricted license. The program does not silently change solvers when a Gurobi run fails. Licensing details: [Gurobi documentation](https://support.gurobi.com/hc/en-us/articles/360051597492-How-do-I-resolve-a-Model-too-large-for-size-limited-Gurobi-license-error).

## Local source-data workflow

```bash
python run.py import-zip /absolute/path/to/AnonymousModel.zip
python run.py inspect --data data/private/anonymous
python run.py solve --data data/private/anonymous --output reports/anonymous-baseline.json
```

`data/private/` and `reports/` are excluded from Git. Public examples and CI use only the independently generated demo data. ZIP import copies a fixed list of data filenames, without extracting arbitrary archive entries.

Reference comparison checks total, production, transportation, warehouse handling, and fixed operating costs separately. A numerical discrepancy is recorded explicitly with `matches: false`; a close total cost is not labeled an exact reproduction.

## Validation

```bash
python -m unittest discover -s tests -v
```

Tests cover hand-calculated costs, the marginal cost of demand, rerouting, signed cost coefficients, preservation of minimum-flow rules during disruption, infeasible demand, duplicate/missing data, and rejection of unsupported edits. The optional Gurobi test runs when its dependency is installed. GitHub Actions is configured for the public demo; hosted CI has not run until the repository is published.
