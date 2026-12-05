# Project interview notes

## Why did you use the DeepSeek API directly?

The interaction needs one structured response to prepare a scenario and an optional
second response to explain the result. Direct API calls keep the JSON contract,
validation, errors and tests visible in the code. The app lets the user confirm
the validated edits before running the solver.

## Why disable Gurobi dual reductions?

The application handles infeasible and unbounded results differently. Setting
`DualReductions = 0` helps Gurobi distinguish those outcomes. The infeasibility
diagnostics run only when the solver reports an infeasible model.

## How do you keep the explanation grounded?

The parser only accepts the supported operations and validates the IDs and numeric
parameters against the network. The solver computes the plans, and Python computes
the reported costs, differences and feasible sensitivity estimates. The LLM
receives structured solver facts. A live response once described a 0.0120% increase
as 1.20%. The CLI now checks recognized percentage magnitudes against its results,
and the app displays the computed totals directly. The check covers percentage
magnitude. It does not verify every claim in generated prose.

## How would you scale the model?

The Original Network LP has 2,394 variables and 546 constraints and uses a sparse
constraint matrix. The outage screen evaluates each candidate independently. If a
variable is exactly zero in the baseline optimum, closing that option leaves the
old optimum feasible, so its cost stays optimal. The screen reused the baseline for
2,266 candidates and re-optimized 128. All statuses and cost differences matched
an exhaustive HiGHS sweep on the same network. One local before-and-after run took
10.70 seconds and 0.93 seconds, respectively. A larger network would need its own
benchmark.

## What does a shadow price mean here?

It measures the local cost change per unit of one flow rule's right-hand side.
Gurobi reports the range where its optimal basis remains valid. Changes beyond that range and combined edits are tested by re-optimizing.
For AGGFLOWCON_1208, reducing the minimum by 1,000 units within the valid range
predicted a reduction of 31.703444 cost units, which matched the re-optimized
result to within 0.000001.
