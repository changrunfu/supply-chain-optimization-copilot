# Portfolio development roadmap

## Milestone 1: deterministic foundation

- [x] Load the eleven CSV input tables with key and relationship checks.
- [x] Construct a solver-independent static multi-product network LP.
- [x] Implement HiGHS and optional Gurobi adapters.
- [x] Provide independently generated public demo data and hand-calculated outcomes.
- [x] Support validated demand changes, freight-cost changes, and lane closures.
- [x] Compare baseline and scenario costs and handle infeasibility.
- [x] Add automated local tests and a GitHub Actions workflow.
- [ ] Publish the repository and confirm the hosted CI run.
- [ ] Finish reconciling the source reference's transportation-cost discrepancy.

## Milestone 2: explicit MILP extension

- [ ] Define additional capacity and optional-facility inputs independently of the source tables.
- [ ] Add binary facility decisions and tightly justified variable bounds.
- [ ] Verify capacity shocks, fixed-decision LP diagnostics, and full MILP re-solves.
- [ ] Add Gurobi IIS diagnostics with business-readable constraint labels.

## Milestone 3: natural-language interaction

- [ ] Translate requests into the existing scenario contract.
- [ ] Reject unknown entities and request clarification for ambiguous changes.
- [ ] Generate explanations from computed results with traceable numbers.
- [ ] Build an evaluation set and measure actual translation accuracy, unsupported edits, and latency.

## Milestone 4: demonstration and resume update

- [ ] Build a compact Streamlit interface.
- [ ] Record a reproducible demo of feasible and infeasible disruptions.
- [ ] Add API/container deployment only if the demo needs it.
- [ ] Update resume bullets using implemented features and measured results.
