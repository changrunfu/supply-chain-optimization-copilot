# Baseline mathematical model

## Scope

The imported tables describe a static multi-product network with existing facilities, eligible production, directed transportation options, customer demand, per-unit costs, fixed operating costs, and aggregate flow rules.

The first reconstruction is a **continuous LP**. The baseline has unlimited production at eligible site-product pairs. Scenarios can supply an explicit per-product production cap in units. Facility opening decisions and time-indexed inventories would require additional inputs.

## Decisions

- `x[s,d,p,m] >= 0`: product units shipped on each listed origin/destination/product/mode option.
- `q[s,p] >= 0`: product units made on each listed production eligibility option.

## Objective

Minimize:

```text
sum(transport_unit_cost[a] * x[a])
  + sum(outbound_handling_cost[origin[a], product[a]] * x[a])
  + sum(production_unit_cost[s,p] * q[s,p])
  + sum(existing_facility_fixed_cost[s])
```

Existing-facility fixed operating costs are constants, not optimization decisions. The objective uses the supplied quantity basis. Cost coefficients may be negative and are preserved without clipping; unboundedness is a solver outcome, not silently repaired.

## Constraints

For each modeled site-product pair:

```text
production + incoming shipments - outgoing shipments = customer demand
```

Demand is zero at facilities and at customer-product pairs without a demand record. Production variables exist only for eligible site-product pairs. A scenario cap adds q[s,p] <= limit at the selected source. Customer demand must be fully served. Split deliveries and transshipment are allowed.

For each `FLOW_CONSTRAINTS` row, sum matching shipments over the specified mode or all modes and enforce the supplied minimum, maximum, or equality. A lane closure fixes its transport variables to zero; it does not delete a minimum-flow business rule. Therefore a disruption may correctly make a scenario infeasible.

## Accounting conventions and limits

- Missing outbound handling-cost entries are interpreted as zero. This convention is explicit and should be checked against the original modeling specification when reproducing a source model.
- `TPCost` is treated as cost per product unit. No weight, volume, shipment-size pricing, or distance conversion is inferred.
- `Inventory.DOSWindow`, product weight/volume, and transportation metadata are validated or retained in source CSVs but do not create holding-cost, service-level, lead-time, or asset-capacity constraints in this static reconstruction.
- Nonzero production lead times are rejected rather than silently ignored.
- No demand penalty, revenue, service-level, safety stock, or opening/closing decisions are inferred.
- The reference report's negative max-profit objective is distinct from its positive total cost. Comparison uses the explicitly labeled cost components.
- Dual values are continuous-LP sensitivities for the implemented model. They are not a guarantee about a future MILP's global response to a change.

## Independent result checks

After solving, the program checks all row bounds and variable bounds. A violation above `1e-4` raises an error. Reports include the maximum violation, solver status, model dimensions, cost breakdown, nonzero flows, production, and LP duals.

Reference costs are compared component by component, using absolute tolerance 0.1 and relative tolerance `1e-6`. A mismatch remains visible in the JSON report. Agreement of objective values alone does not establish equality of business rules or prove that a unique flow plan exists.

## Flow-rule sensitivity

For each optimal LP, the report records the observed flow, slack and RHS marginal
value for each business flow rule. Gurobi also reports the single-RHS interval
when an optimal basis is available. The SciPy HiGHS adapter reports the marginal
value with the range marked unavailable. For a proposed RHS within a verified
interval, the objective change is the marginal value multiplied by the RHS
change. The interval applies while all other model inputs stay fixed. A what-if
solve reports the actual cost and flow changes, whether or not an estimate was
available.

The single-outage screen reuses an optimal baseline when a candidate decision
variable is exactly zero in the full solution vector. The baseline remains
feasible after setting its upper bound to zero, and tightening a bound cannot
improve a minimization objective with unchanged costs. Positive quantities,
including quantities below the display threshold, are re-optimized.
