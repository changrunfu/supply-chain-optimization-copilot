"""Read the supplied CSV schema without executing or extracting archive members."""
from __future__ import annotations

import csv
from dataclasses import dataclass
import json
import math
from pathlib import Path
import zipfile


TABLES = (
    "Demand", "FLOW_CONSTRAINTS", "Inventory", "Inventory_COSTS", "Production",
    "Production_COSTS", "Products", "Sites", "Sites_FIXED_COSTS",
    "Transportations", "Transportation_COSTS",
)
ORIGINAL_DATA = Path("data/original_supply_chain_data")
REFERENCE_SUMMARY = Path("reference/cost_summary.json")
LEGACY_SUMMARY = "output/OptimizationOutputNetworkSummary.txt"
REFERENCE_FIELDS = {"total": "TotalCost", "production": "TotalProductionCost",
                    "transportation": "TotalTransportationCost", "warehousing": "TotalOutboundWarehousingCost",
                    "fixed": "TotalFixedOperatingCost"}


@dataclass(frozen=True)
class Arc:
    origin: str
    destination: str
    product: str
    mode: str
    transport_cost: float
    handling_cost: float

    @property
    def key(self) -> tuple[str, str, str, str]:
        return self.origin, self.destination, self.product, self.mode


@dataclass(frozen=True)
class Production:
    site: str
    product: str
    cost: float
    limit: float = math.inf


@dataclass(frozen=True)
class FlowRule:
    name: str
    origin: str
    destination: str
    product: str
    mode: str
    sense: str
    rhs: float

    def matches(self, arc: Arc) -> bool:
        return (arc.origin == self.origin and arc.destination == self.destination
                and arc.product == self.product
                and (self.mode == "(ALL)" or arc.mode == self.mode))


@dataclass(frozen=True)
class Network:
    sites: dict[str, str]
    products: tuple[str, ...]
    demand: dict[tuple[str, str], float]
    arcs: tuple[Arc, ...]
    production: tuple[Production, ...]
    rules: tuple[FlowRule, ...]
    fixed_cost: float
    source: Path

    def summary(self) -> dict:
        return {
            "sites": len(self.sites),
            "facilities": sum(t != "Customer" for t in self.sites.values()),
            "customers": sum(t == "Customer" for t in self.sites.values()),
            "products": len(self.products), "demand_records": len(self.demand),
            "demand_units": sum(self.demand.values()),
            "production_sites": len({p.site for p in self.production}),
            "production_options": len(self.production),
            "transport_options": len(self.arcs),
            "flow_rules": len(self.rules), "fixed_cost": self.fixed_cost,
        }


def number(value: str, field: str, nonnegative: bool = True) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid numeric value in {field}: {value!r}") from exc
    if not math.isfinite(result) or (nonnegative and result < 0):
        condition = "finite and nonnegative" if nonnegative else "finite"
        raise ValueError(f"{field} must be {condition}: {value!r}")
    return result


def read_table(path: Path, delimiter: str = ",") -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream, delimiter=delimiter))


def unique(rows: list[dict], fields: tuple[str, ...], table: str) -> dict:
    result = {}
    for row in rows:
        try:
            key = tuple(row[f] for f in fields)
        except KeyError as exc:
            raise ValueError(f"Missing column in {table}: {exc}") from exc
        if any(v is None or not v.strip() for v in key):
            raise ValueError(f"Empty key in {table}")
        if key in result:
            raise ValueError(f"Duplicate key in {table}: {key}")
        result[key] = row
    return result


def load_network(root: str | Path) -> Network:
    root = Path(root)
    tables = {name: read_table(root / "input" / f"{name}.csv") for name in TABLES}
    site_rows = unique(tables["Sites"], ("s(SITES)",), "Sites")
    sites = {key[0]: row["Site_type"] for key, row in site_rows.items()}
    if any(t not in {"Customer", "Existing Facility"} for t in sites.values()):
        raise ValueError("This baseline supports Customer and Existing Facility sites only")
    products = tuple(key[0] for key in unique(tables["Products"], ("p(PRODUCTS)",), "Products"))
    if not sites or not products:
        raise ValueError("Sites and Products must not be empty")

    def check(site: str, product: str, facility: bool = False) -> None:
        if site not in sites or product not in products:
            raise ValueError(f"Unknown site/product: {site}/{product}")
        if facility and sites[site] == "Customer":
            raise ValueError(f"Expected a facility, got customer {site}")

    demand = {}
    for (customer, product), row in unique(tables["Demand"], ("c(CUSTOMERS)", "p(PRODUCTS)"), "Demand").items():
        check(customer, product)
        if sites[customer] != "Customer":
            raise ValueError(f"Demand belongs to a non-customer: {customer}")
        demand[customer, product] = number(row["Demand"], "Demand")

    handling = {}
    for (site, product), row in unique(tables["Inventory_COSTS"], ("f(FACILITIES)", "p(PRODUCTS)"), "Inventory_COSTS").items():
        check(site, product, facility=True)
        handling[site, product] = number(row["OutboundCost"], "OutboundCost", nonnegative=False)
    for (site, product), row in unique(tables["Inventory"], ("f(FACILITIES)", "p(PRODUCTS)"), "Inventory").items():
        check(site, product, facility=True)
        number(row["DOSWindow"], "DOSWindow")

    p_fields = ("s(MAKE_SITES)", "p(PRODUCTS)")
    eligible = unique(tables["Production"], p_fields, "Production")
    production_costs = unique(tables["Production_COSTS"], p_fields, "Production_COSTS")
    if eligible.keys() != production_costs.keys():
        raise ValueError("Production eligibility and cost keys do not match")
    production = []
    for (site, product), row in eligible.items():
        check(site, product, facility=True)
        if number(row["pr_leadtime"], "pr_leadtime") != 0:
            raise ValueError("Nonzero production lead times need a time-expanded model")
        production.append(Production(site, product, number(production_costs[site, product]["PRCost"], "PRCost", nonnegative=False)))

    a_fields = ("s(SITES)", "d(SITES)", "p(PRODUCTS)", "m(MODES)")
    c_fields = ("s(FACILITIES)", "d(SITES)", "p(PRODUCTS)", "m(MODES)")
    arc_rows = unique(tables["Transportations"], a_fields, "Transportations")
    costs = unique(tables["Transportation_COSTS"], c_fields, "Transportation_COSTS")
    if arc_rows.keys() != costs.keys():
        raise ValueError("Transportation and transportation cost keys do not match")
    arcs = []
    for (origin, destination, product, mode), row in arc_rows.items():
        check(origin, product, facility=True)
        check(destination, product)
        for field in ("TPTime", "TPDistance", "avg_shipment_weight"):
            number(row[field], field)
        arcs.append(Arc(origin, destination, product, mode,
                        number(costs[origin, destination, product, mode]["TPCost"], "TPCost", nonnegative=False),
                        handling.get((origin, product), 0.0)))

    rules = []
    for (name,), row in unique(tables["FLOW_CONSTRAINTS"], ("exp_name(EXPRESSIONS)",), "FLOW_CONSTRAINTS").items():
        check(row["B_Sites"], row["B_Products"], facility=True)
        check(row["B_Destinations"], row["B_Products"])
        sense = {"Min": ">=", "Max": "<=", "Equal": "="}.get(row["B_ConTypes_temp"])
        if row["B_ExpBasis_temp"] != "Quantity" or sense is None:
            raise ValueError(f"Unsupported flow-rule basis or type: {name}")
        rule = FlowRule(name, row["B_Sites"], row["B_Destinations"], row["B_Products"],
                        row["B_Modes"], sense, number(row["B_ConRhs"], "B_ConRhs"))
        if not any(rule.matches(arc) for arc in arcs):
            raise ValueError(f"Flow rule has no matching transportation options: {name}")
        rules.append(rule)

    fixed_cost = 0.0
    for (site,), row in unique(tables["Sites_FIXED_COSTS"], ("f(FACILITIES)",), "Sites_FIXED_COSTS").items():
        if site not in sites or sites[site] == "Customer":
            raise ValueError(f"Unknown facility in fixed costs: {site}")
        fixed_cost += number(row["FixedOperating_cost"], "FixedOperating_cost", nonnegative=False)
    return Network(sites, products, demand, tuple(arcs), tuple(production), tuple(rules), fixed_cost, root)


def parse_reference_costs(text: str, *, legacy: bool = False) -> dict[str, float]:
    if legacy:
        rows = list(csv.DictReader(text.splitlines(), delimiter="\t"))
        if len(rows) != 1:
            raise ValueError("Expected exactly one legacy reference summary row")
        costs = {key: rows[0][column] for key, column in REFERENCE_FIELDS.items()}
    else:
        costs = json.loads(text)["costs"]
    return {key: number(costs[key], f"Reference {key}", nonnegative=False) for key in REFERENCE_FIELDS}


def import_archive(archive: str | Path, destination: str | Path) -> Path:
    """Import the input tables and normalize an optional reference summary."""
    destination = Path(destination)
    if destination.exists():
        raise ValueError(f"Destination already exists: {destination}")
    with zipfile.ZipFile(archive) as zipped:
        candidates = [n.removesuffix("input/Demand.csv") for n in zipped.namelist()
                      if n.endswith("input/Demand.csv")]
        if len(candidates) != 1:
            raise ValueError("Expected exactly one input/Demand.csv in the archive")
        prefix = candidates[0]
        names = [f"input/{name}.csv" for name in TABLES]
        available = set(zipped.namelist())
        reference_name = next((name for name in (REFERENCE_SUMMARY.as_posix(), LEGACY_SUMMARY)
                               if prefix + name in available), None)
        if reference_name:
            names.append(reference_name)
        payloads = {}
        for name in names:
            info = zipped.getinfo(prefix + name)
            if info.file_size > 20_000_000:
                raise ValueError(f"Unexpectedly large data file: {name}")
            payloads[name] = zipped.read(info)
        if reference_name:
            raw = payloads.pop(reference_name).decode("utf-8-sig")
            costs = parse_reference_costs(raw, legacy=reference_name == LEGACY_SUMMARY)
            payloads[REFERENCE_SUMMARY.as_posix()] = (json.dumps(
                {"source": "Imported network reference totals", "costs": costs}, indent=2
            ) + "\n").encode("utf-8")
        for name, payload in payloads.items():
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
    return destination
