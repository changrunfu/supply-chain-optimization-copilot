# Portfolio development roadmap

## Milestone 1: deterministic foundation

- [x] Load the eleven CSV input tables with key and relationship checks.
- [x] Construct a solver-independent static multi-product network LP.
- [x] Implement HiGHS and optional Gurobi adapters.
- [x] Provide independently generated test fixtures and hand-calculated outcomes.
- [x] Support six scenario edits and full-demand feasibility screening for individual transport and production outages.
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

- [x] Implement DeepSeek translation into the existing scenario contract.
- [x] Validate unknown entities and handle model-generated clarification questions.
- [x] Generate explanations from computed results, preserving the solver report on API failure.
- [x] Verify the live API with a locally configured key.
- [ ] Build an evaluation set and measure actual translation accuracy, unsupported edits, and latency.

## Milestone 4: demonstration and resume update

- [x] Build a Streamlit interface for reviewing edits, solving and comparing scenarios.
- [ ] Record a reproducible demo of feasible and infeasible disruptions.
- [ ] Add API/container deployment only if the demo needs it.
- [ ] Update resume bullets using implemented features and measured results.
