"""A planner's workspace for comparing supply-chain scenarios."""
import json
from pathlib import Path
import sys

import altair as alt
import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from supply_chain_copilot.data import ORIGINAL_DATA, load_network
from supply_chain_copilot.llm import (
    DeepSeekClient, explain_operations, parse_request, result_facts, uses_latin_script,
)
from supply_chain_copilot.model import build_model, solve
from supply_chain_copilot.scenario_run import solve_scenario
from supply_chain_copilot.scenarios import apply_scenario
from network_map import (
    SITE_STYLES, changed_pairs, flow_totals,
    map_layout, map_panel, plan_map, selected_flow_rows,
)


TITLE = "Supply Chain Scenario Simulator"


COST_LABELS = {
    "production": "Production", "transportation": "Transportation",
    "warehousing": "Warehouse handling", "fixed": "Fixed operations",
}


def english_error(message, error):
    detail = str(error)
    return f"{message} {detail}" if detail and uses_latin_script(detail) else message


def format_units(value, signed=False):
    """Use grouped digits for both small and multi-million-unit quantities."""
    number = f"{value:+,.3f}" if signed else f"{value:,.3f}"
    return number.rstrip("0").rstrip(".")


def describe_change(change):
    operation = change["type"]
    if operation in {"adjust_demand", "demand_multiplier"}:
        target = f"{change['customer']} / {change['product']}"
        if "value" in change:
            return f"Set demand for {target} to {format_units(change['value'])} units"
        if "delta" in change:
            return f"Change demand for {target} by {format_units(change['delta'], signed=True)} units"
        return f"Scale demand for {target} by {change['multiplier']:g}×"
    if operation in {"close_lane", "freight_multiplier"}:
        target = (f"{change['origin']} → {change['destination']} · "
                  f"{change.get('product', 'all products')} · {change.get('mode', 'all modes')}")
        if operation == "close_lane":
            return f"Close {target}"
        return f"Scale freight rate by {change['multiplier']:g}× on {target}"
    if operation == "set_rule_rhs":
        return f"Set flow rule {change['rule']} to {format_units(change['rhs'])} units"
    target = f"{change['site']} / {change['product']}"
    if operation == "production_cost_multiplier":
        return f"Scale unit production cost at {target} by {change['multiplier']:g}×"
    return f"Limit production at {target} to {format_units(change['limit'])} units"


def show_diagnostics(details):
    if details["demand_only_status"] == "optimal":
        st.write("The edited network could serve all demand with the flow rules relaxed. "
                 "The full set of rules makes this scenario infeasible.")
    elif details["demand_only_status"] == "infeasible":
        st.write("The edited transport routes or production limits prevent full service "
                 "even when flow rules are relaxed.")
    else:
        st.write("The additional check with flow rules relaxed was inconclusive.")
    for row in details["unreachable_demand"]:
        st.text(f"No path from production to {row['customer']} for {row['product']} "
                f"({format_units(row['demand'])} units required).")
    for row in details["aggregate_production_shortfalls"]:
        st.text(f"{row['product']} demand is {format_units(row['demand'])} units. "
                f"Combined production limit is {format_units(row['production_limit'])} units.")
    for name in details["rules_without_open_lanes"]:
        st.text(f"Flow rule {name} requires shipments on lanes that are all closed.")


def show_network_data(network, layout, baseline):
    st.subheader("Network data")
    shipments, sites, demand, production, targets = st.tabs(
        ["Baseline shipments", "Sites", "Demand", "Production", "Editable targets"])
    with shipments:
        st.caption("Shipments with positive flow in the solved baseline. "
                   "These filters apply to this table.")
        products, modes = st.columns(2)
        product = products.selectbox("Product ID", [None, *network.products],
                                     format_func=lambda value: value or "All products",
                                     help="The item carried on a shipment, such as P7.")
        mode = modes.selectbox("Shipping mode code", [None, *sorted({a.mode for a in network.arcs})],
                               format_func=lambda value: value or "All modes",
                               help="A shipping option code from the source data, such as M2.")
        rows = [{"Origin": row["origin"], "Destination": row["destination"], "Product": row["product"],
                 "Shipping mode": row["mode"], "Units": row["units"]}
                for row in selected_flow_rows(baseline)
                if (product is None or row["product"] == product)
                and (mode is None or row["mode"] == mode)]
        if rows:
            st.dataframe(rows, hide_index=True, width="stretch", height=310)
        else:
            st.info("No positive baseline shipments match the selection."
                    if baseline["status"] == "optimal" else "An optimal baseline is unavailable.")
    with sites:
        rows = [{"Site ID": site, "Type": role} for site, role in sorted(layout.roles.items())]
        if layout.geographic:
            for row in rows:
                row["Longitude"], row["Latitude"] = layout.positions[row["Site ID"]]
        st.dataframe(rows, hide_index=True, width="stretch", height=310)
    with demand:
        st.dataframe([{"Customer": site, "Product": sku, "Required units": units}
                      for (site, sku), units in sorted(network.demand.items())],
                     hide_index=True, width="stretch", height=310)
    with production:
        st.caption("Eligible facility and product combinations, including those assigned zero units.")
        quantities = {(row["site"], row["product"]): row["units"] for row in baseline["production"]}
        st.dataframe([{"Facility": p.site, "Product": p.product,
                       "Unit cost": p.cost, "Baseline production (units)":
                       quantities.get((p.site, p.product), 0) if baseline["status"] == "optimal" else None}
                      for p in sorted(network.production, key=lambda option: (option.site, option.product))],
                     hide_index=True, width="stretch", height=310)
    with targets:
        operation = st.selectbox("What do you want to change?",
                                 ["Customer demand", "Production", "Shipping", "Flow rule"])
        if operation == "Customer demand":
            options = [f"{site} / {sku}" for site, sku in sorted(network.demand)]
        elif operation == "Production":
            options = sorted(f"{p.site} / {p.product}" for p in network.production)
        elif operation == "Shipping":
            origins = sorted({arc.origin for arc in network.arcs})
            origin = st.selectbox("Shipping origin", origins, index=None)
            options = sorted(f"{arc.origin} → {arc.destination} / {arc.product} / {arc.mode}"
                             for arc in network.arcs if arc.origin == origin)
            st.caption("Includes eligible shipping options with zero flow in the baseline.")
        else:
            options = [f"{r.name} · {r.origin} → {r.destination} / {r.product} / {r.mode} "
                       f"({r.sense} {format_units(r.rhs)})" for r in network.rules]
        if options:
            target = st.selectbox("Eligible target", options, index=None, key=f"target-{operation}")
            if target:
                st.code(target, language=None)
                st.caption("Copy this target into your request and specify the change to test.")


def show_baseline(network, layout, baseline):
    st.header("Baseline network")
    if baseline["status"] == "optimal":
        st.caption(f"All baseline demand is met · Minimum cost {baseline['costs']['total']:,.2f} "
                   "in the dataset’s cost units.")
    else:
        st.warning(f"Baseline status: {baseline['status']}. Showing site locations.")
    flows = selected_flow_rows(baseline)
    st.html(map_panel(plan_map(network, layout, baseline, flows, "Baseline plan",
                               max(flow_totals(flows).values(), default=0))),
            unsafe_allow_javascript=True)
    st.caption(f"{len(flows):,} shipping options with positive flow. "
               "Each line groups shipments in one direction between two sites. "
               "Wider lines carry more units.")
    st.html("".join(
        f'<p style="margin:0 0 .2rem"><b><span style="color:{color}">{symbol}</span> '
        f'{role} ({sum(value == role for value in layout.roles.values())})</b> · {definition}</p>'
        for role, (symbol, color, definition) in SITE_STYLES.items()
    ))


def show_map_comparison(network, layout, report):
    st.subheader("Where does the shipment plan change?")
    baseline, scenario = report["baseline"], report["scenario_result"]
    old, new = selected_flow_rows(baseline), selected_flow_rows(scenario)
    maximum = max([*flow_totals(old).values(), *flow_totals(new).values()], default=0)
    comparable = report["comparison"]["cost_comparison_available"]
    changed = changed_pairs(old, new) if comparable else frozenset()
    modified, closed = apply_scenario(network, report["scenario"])
    closed_pairs = {}
    for origin, destination, product, mode in sorted(closed):
        closed_pairs.setdefault((origin, destination), []).append(f"{product} · {mode}")
    affected = {r["customer"] for r in report.get("infeasibility", {}).get("unreachable_demand", [])}
    changes_only = comparable and st.checkbox("Show changed routes only")
    title = "Scenario" if scenario["status"] == "optimal" else "Scenario · no optimal plan"
    st.html(map_panel(
        plan_map(network, layout, baseline, old, "Baseline", maximum,
                 changed=changed, changes_only=changes_only),
        plan_map(modified, layout, scenario, new, title, maximum, changed=changed,
                 closed=closed_pairs, affected=affected, changes_only=changes_only),
    ), unsafe_allow_javascript=True)
    if comparable:
        st.caption("Both maps use the same map extent and line weights. Amber shows where a "
                   "product or shipping mode changed quantity, even if total route volume stayed the same. "
                   "A red × marks a closed shipping option.")
    else:
        st.caption("A red × marks a closed shipping option. Red sites mark customers "
                   "with no path from a production facility in the reachability check.")


def show_flow_changes(facts):
    st.subheader("How does the plan change?")
    flows = facts["flows_changes"]
    if flows["count"]:
        rows = []
        route_labels = []
        for flow in flows["shown"][:6]:
            route = f"{flow['origin']} → {flow['destination']} · {flow['product']} · {flow['mode']}"
            route_labels.append(route)
            rows.extend([
                {"Route": route, "Plan": "Baseline", "Units": flow["before"]},
                {"Route": route, "Plan": "Scenario", "Units": flow["after"]},
            ])
        for direction, sign in (("Largest increase", 1), ("Largest decrease", -1)):
            flow = next((row for row in flows["shown"] if row["delta"] * sign > 0), None)
            if flow:
                st.caption(f"{direction} · {flow['origin']} → {flow['destination']} "
                           f"({flow['product']}, {flow['mode']}): "
                           f"{format_units(flow['before'])} → {format_units(flow['after'])} units")
        chart = alt.Chart(alt.Data(values=rows)).mark_bar(cornerRadiusEnd=3).encode(
            x=alt.X("Units:Q", title="Units shipped", axis=alt.Axis(format="~s", tickCount=5)),
            y=alt.Y("Route:N", title=None, sort=route_labels, axis=alt.Axis(labelLimit=175)),
            yOffset=alt.YOffset("Plan:N", sort=["Baseline", "Scenario"]),
            color=alt.Color("Plan:N", title=None,
                            scale=alt.Scale(domain=["Baseline", "Scenario"],
                                            range=["#657c95", "#9e5e18"]),
                            legend=alt.Legend(orient="top")),
            tooltip=["Route:N", "Plan:N", alt.Tooltip("Units:Q", format=",.3~f")],
        ).properties(height=alt.Step(25))
        st.altair_chart(chart, width="stretch")
        st.caption(f"Showing {min(6, flows['count'])} of {flows['count']} changed shipping options, "
                   "ordered by the size of the change.")
    else:
        st.write("Shipment quantities stay the same across the two plans.")

    for label, group, identifiers in (
        ("Shipment quantities", flows, {"Origin": "origin", "Destination": "destination",
                                        "Product": "product", "Mode": "mode"}),
        ("Production quantities", facts["production_changes"], {"Facility": "site", "Product": "product"}),
    ):
        if group["count"]:
            st.markdown(f"**{label}**")
            rows = [{**{col: row[key] for col, key in identifiers.items()},
                     "Baseline (units)": row["before"], "Scenario (units)": row["after"],
                     "Change (units)": row["delta"]} for row in group["shown"]]
            st.dataframe(rows, hide_index=True, width="stretch")
        else:
            st.caption(f"{label} stay the same.")


def show_costs(report):
    st.subheader("How much does it cost?")
    baseline = report["baseline"]["costs"]
    scenario = report["scenario_result"]["costs"]
    comparison = report["comparison"]
    delta = comparison["cost_delta"]
    percent = comparison["total_cost_delta_pct"]
    baseline_col, scenario_col, change_col = st.columns(3)
    baseline_col.metric("Baseline cost", f"{baseline['total']:,.2f}")
    scenario_col.metric("Scenario cost", f"{scenario['total']:,.2f}")
    change_col.metric("Cost change", f"{delta['total']:+,.2f}",
                      f"{percent:+.6g}%" if percent is not None else None, delta_color="inverse")
    st.caption("Costs are in the dataset’s original units. Changes are scenario minus baseline.")
    st.dataframe([
        {"Cost component": label, "Baseline": f"{baseline[key]:,.2f}",
         "Scenario": f"{scenario[key]:,.2f}", "Change": f"{delta[key]:+,.2f}"}
        for key, label in COST_LABELS.items()
    ], hide_index=True, width="stretch")


def show_result(network, layout, report):
    st.subheader("Can demand be met?")
    status = report["scenario_result"]["status"]
    if status == "optimal":
        st.success("All scenario demand can be met. The solver found a minimum-cost plan.")
    elif status == "infeasible":
        st.error("No plan satisfies all scenario demand and constraints.")
        show_diagnostics(report["infeasibility"])
    else:
        st.warning(f"Solver status: {status}. An optimal supply plan has not been confirmed.")

    show_map_comparison(network, layout, report)
    if report["comparison"]["cost_comparison_available"]:
        show_flow_changes(result_facts(report, max_changes=None))
        show_costs(report)
    else:
        st.caption("A cost and shipment comparison requires an optimal plan for both runs.")

    if st.button("Explain results in English"):
        with st.spinner("Asking DeepSeek to summarize the solver results…"):
            try:
                client = DeepSeekClient.from_settings(ROOT / ".env")
                report["explanation"] = explain_operations(client, report)
                report.pop("explanation_error", None)
            except (ValueError, RuntimeError, OSError) as exc:
                report["explanation_error"] = str(exc)
    if "explanation_error" in report:
        st.warning(english_error("Explanation unavailable.", report["explanation_error"]))
    if "explanation" in report and uses_latin_script(report["explanation"]):
        with st.expander("DeepSeek explanation", expanded=True):
            st.text(report["explanation"])
    with st.expander("Solver details"):
        baseline = report["baseline"]
        scenario = report["scenario_result"]
        st.text(f"Solver: {scenario['solver']} · {scenario['model_type']}\n"
                f"Baseline: {baseline['status']} · Scenario: {status}\n"
                f"{scenario['variables']:,} variables · {scenario['constraints']:,} constraints")
        st.json(report["scenario"])
    st.download_button("Download scenario report", json.dumps(report, indent=2, ensure_ascii=False,
                       allow_nan=False), file_name="scenario-report.json", mime="application/json")


def main():
    st.set_page_config(page_title=TITLE, layout="wide", initial_sidebar_state="collapsed")
    heading, settings = st.columns([3, 1], vertical_alignment="center")
    heading.title(TITLE)
    source_path = None
    dataset = "Original network"
    for path in (ROOT / ORIGINAL_DATA, ROOT / "data" / "private" / "anonymous"):
        if (path / "input" / "Sites.csv").is_file():
            source_path = path
            break
    if source_path is None:
        st.error("Original network data is missing. Place the supplied input folder in "
                 "data/private/anonymous.")
        return
    try:
        network = load_network(source_path)
        layout = map_layout(network)
    except (OSError, ValueError, KeyError) as exc:
        st.error(english_error("Unable to load the original network. Check the input files.", exc))
        return
    heading.caption(f"{dataset} · {len(network.sites):,} sites · {len(network.products):,} products")
    solver = settings.selectbox("Solver", ["HiGHS", "Gurobi"],
                          help="Applies to both the baseline and the scenario. Gurobi requires a configured license.")
    cache_key = network, solver
    cached = st.session_state.get("baseline")
    if not cached or cached[0] != cache_key:
        try:
            with st.spinner(f"Solving the baseline with {solver}…"):
                cached = cache_key, solve(build_model(network), solver.lower())
                st.session_state["baseline"] = cached
        except (OSError, RuntimeError, ValueError) as exc:
            st.error(english_error(f"{solver} could not solve the baseline.", exc))
            return
    baseline = cached[1]
    show_baseline(network, layout, baseline)
    show_network_data(network, layout, baseline)
    st.header("Try a scenario")
    st.caption("Preview changes checks how DeepSeek understood your request. "
               "Review the interpretation before running the scenario.")
    request = st.text_area("What would you like to change?",
                           placeholder="Close F61 → CZ3 for P7 on M2 and compare the supply plan.")
    st.caption("Enter your request in any language. DeepSeek previews it in English using the network records.")
    preview_key = network, request
    preview = st.session_state.get("preview")
    plan = preview[1] if preview and preview[0] == preview_key else None
    clarification = preview[2] if plan else []

    def submit_preview(turns):
        if not request.strip():
            raise ValueError("Enter a change to preview.")
        st.session_state.pop("analysis", None)
        with st.spinner("Interpreting the scenario…"):
            client = DeepSeekClient.from_settings(ROOT / ".env")
            result = parse_request(client, network, request, clarifications=turns, english_output=True)
            st.session_state["preview"] = (preview_key, result, turns)
            return result

    if st.button("Preview changes"):
        st.session_state.pop("preview", None)
        try:
            plan = submit_preview([])
            clarification = []
        except (OSError, RuntimeError, ValueError) as exc:
            st.error(english_error("The request could not be previewed.", exc))
            plan = None
    if plan and plan["status"] == "clarification":
        question = plan["question"]
        if not uses_latin_script(question):
            question = "Please specify the change, the target IDs, and any applicable quantity or rate."
        st.info(question)
        with st.form("clarify-request", clear_on_submit=True):
            answer = st.text_input("Your clarification")
            clarified = st.form_submit_button("Update preview")
        if clarified:
            if not answer.strip():
                st.warning("Enter an answer to update the preview.")
            else:
                try:
                    submit_preview([*clarification, (question, answer.strip())])
                    st.rerun()
                except (OSError, RuntimeError, ValueError) as exc:
                    st.error(english_error("The clarification could not be previewed.", exc))
        return
    scenario = plan["scenario"] if plan else None
    if scenario is None:
        return
    if not uses_latin_script(scenario["name"]):
        scenario = {**scenario, "name": "Supply chain scenario"}
    changes = [describe_change(change) for change in scenario["changes"]]
    with st.container(border=True):
        st.subheader("Review changes")
        if uses_latin_script(plan["interpretation"]):
            st.caption("DeepSeek's interpretation")
            st.text(plan["interpretation"])
        else:
            st.caption("Proposed actions from the validated scenario")
            st.text("\n".join(changes))
        st.dataframe([{"Proposed change": change} for change in changes],
                     hide_index=True, width="stretch")
        submitted = st.button("Run scenario", type="primary")
    analysis_key = (preview_key, solver, scenario)
    if submitted:
        st.session_state.pop("analysis", None)
        with st.spinner("Solving the scenario…"):
            try:
                report = solve_scenario(network, scenario, solver.lower(), baseline=baseline)
                st.session_state["analysis"] = (analysis_key, report)
            except (OSError, RuntimeError, ValueError, KeyError) as exc:
                st.error(english_error("Unable to complete the solve.", exc))
    stored = st.session_state.get("analysis")
    if stored and stored[0] == analysis_key:
        show_result(network, layout, stored[1])


if __name__ == "__main__":
    main()
