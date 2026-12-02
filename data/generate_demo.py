"""Generate an entirely synthetic fixture with an independently known optimum.

Production: 180*2 + 120*3 = 720.
Transportation: 300*1 + 150*0.5 + 150*0.8 = 495.
Warehouse handling: 300*0.2 = 60. Fixed operating costs: 150.
Total optimum: 1425. All direct routes are more expensive.
"""
import csv
from pathlib import Path


def generate(root: Path) -> None:
    def write(name, fields, rows):
        target = root / "input" / f"{name}.csv"
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(fields)
            writer.writerows(rows)

    write("Sites", ["s(SITES)", "Site_type", "Site_lat", "Site_long", "Organization_site"],
          [(s, "Customer" if s.startswith("C") else "Existing Facility", 0, 0, "")
           for s in ("F1", "F2", "W", "C1", "C2")])
    write("Products", ["p(PRODUCTS)", "Product_weight", "Product_cubic"],
          [("P1", 1, 1), ("P2", 1, 1)])
    write("Demand", ["c(CUSTOMERS)", "p(PRODUCTS)", "Demand"],
          [("C1", "P1", 100), ("C1", "P2", 50), ("C2", "P1", 80), ("C2", "P2", 70)])
    write("Production", ["s(MAKE_SITES)", "p(PRODUCTS)", "pr_leadtime"],
          [("F1", "P1", 0), ("F2", "P2", 0)])
    write("Production_COSTS", ["s(MAKE_SITES)", "p(PRODUCTS)", "PRCost"],
          [("F1", "P1", 2), ("F2", "P2", 3)])
    write("Inventory", ["f(FACILITIES)", "p(PRODUCTS)", "DOSWindow"],
          [("W", "P1", 0), ("W", "P2", 0)])
    write("Inventory_COSTS", ["f(FACILITIES)", "p(PRODUCTS)", "OutboundCost"],
          [("W", "P1", 0.2), ("W", "P2", 0.2)])
    write("Sites_FIXED_COSTS", ["f(FACILITIES)", "FixedOperating_cost"],
          [("F1", 50), ("F2", 60), ("W", 40)])
    lanes = [("F1", "W", "P1", 1), ("F2", "W", "P2", 1)]
    for customer, cost in (("C1", 0.5), ("C2", 0.8)):
        for factory, product in (("F1", "P1"), ("F2", "P2")):
            lanes.extend((("W", customer, product, cost), (factory, customer, product, 3)))
    write("Transportations", ["s(SITES)", "d(SITES)", "p(PRODUCTS)", "m(MODES)",
                              "TPTime", "TPDistance", "avg_shipment_weight"],
          [(s, d, p, "M1", 0, 0, 1) for s, d, p, cost in lanes])
    write("Transportation_COSTS", ["s(FACILITIES)", "d(SITES)", "p(PRODUCTS)", "m(MODES)", "TPCost"],
          [(s, d, p, "M1", cost) for s, d, p, cost in lanes])
    write("FLOW_CONSTRAINTS", ["exp_name(EXPRESSIONS)", "B_Sites", "B_Destinations", "B_Products",
                               "B_Modes", "B_ExpBasis_temp", "B_ConTypes_temp", "B_ConRhs"],
          [("minimum_F1_W", "F1", "W", "P1", "(ALL)", "Quantity", "Min", 20)])
    output = root / "output" / "OptimizationOutputNetworkSummary.txt"
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(["TotalCost", "TotalProductionCost", "TotalTransportationCost",
                         "TotalOutboundWarehousingCost", "TotalFixedOperatingCost"])
        writer.writerow([1425, 720, 495, 60, 150])


if __name__ == "__main__":
    generate(Path(__file__).parent / "demo")
