"""Responsive maps of solved supply-chain shipments on a local basemap."""
from base64 import b64encode
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from html import escape
import json
import math
from pathlib import Path

from supply_chain_copilot.data import Network, read_table


WIDTH, HEIGHT = 960, 540
SITE_STYLES = {
    "Production Facility": ("◆", "#59468c", "Eligible to make at least one product in the input data."),
    "Other Facility": ("■", "#334155", "A facility with no production option listed. It can handle shipments where the network allows it."),
    "Customer": ("●", "#125b99", "A customer site. Required quantities are listed in Demand."),
}
SHIPMENT_COLOR = "#59728a"
CHANGED_COLOR = "#a45b08"
CLOSURE_COLOR = "#aa3543"
ASSETS = Path(__file__).resolve().parent / "assets"

MAP_CSS = """
<style>
.plan-maps {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%, 400px),1fr));gap:1rem}
.plan-maps figure {margin:0;min-width:0}
.plan-maps figure:only-child {max-width:960px}
.plan-maps figcaption {margin-bottom:.4rem;font-weight:600}
.plan-maps svg {display:block;width:100%;height:auto;aspect-ratio:16/9}
.plan-maps [tabindex] {cursor:pointer}
.plan-map-details {padding:.5rem .65rem;margin-top:.45rem;background:#f2f5f9;border-radius:.35rem;
color:#334155;font-size:.85rem;white-space:pre-line;overflow-wrap:anywhere}
.plan-maps [aria-pressed="true"] .map-route-stroke {stroke-width:3}
.plan-maps [tabindex]:focus-visible {outline:2px solid #125b99}
.plan-map-download {display:inline-block;text-decoration:none;border:1px solid #cbd5e1;border-radius:.35rem;background:white;
color:#334155;padding:.25rem .6rem;margin-top:.45rem;font-size:.8rem}
</style>
"""

MAP_SCRIPT = """
<script>
for (const placeholder of document.querySelectorAll('.plan-maps [data-map-svg]')) {
    const bytes = Uint8Array.from(atob(placeholder.dataset.mapSvg), char => char.charCodeAt(0));
    const parsed = new DOMParser().parseFromString(new TextDecoder().decode(bytes), 'image/svg+xml');
    if (parsed.documentElement.localName === 'svg') {
        const svg = document.importNode(parsed.documentElement, true);
        const details = placeholder.closest('figure').querySelector('.plan-map-details');
        const instruction = details.textContent;
        const selectMark = mark => {
            const previous = svg.querySelector('[aria-pressed="true"]');
            previous?.setAttribute('aria-pressed', 'false');
            const selected = mark && mark !== previous ? mark : null;
            if (selected) selected.setAttribute('aria-pressed', 'true');
            details.textContent = selected ? selected.querySelector('title').textContent : instruction;
        };
        svg.addEventListener('click', event => selectMark(event.target.closest('.plan-map-mark')));
        svg.addEventListener('keydown', event => {
            if (event.key === 'Escape') {
                selectMark(null);
            } else if ((event.key === 'Enter' || event.key === ' ') && event.target.matches('.plan-map-mark')) {
                event.preventDefault();
                selectMark(event.target);
            }
        });
        placeholder.replaceWith(svg);
    }
}
for (const link of document.querySelectorAll('.plan-map-download[data-pending]')) {
    link.removeAttribute('data-pending');
    const svg = link.closest('figure').querySelector('svg');
    if (!svg) continue;
    const image = new Image();
    const svgUrl = URL.createObjectURL(new Blob(
        [new XMLSerializer().serializeToString(svg)], {type: 'image/svg+xml;charset=utf-8'}
    ));
    image.onload = () => {
        try {
            const canvas = document.createElement('canvas');
            canvas.width = svg.viewBox.baseVal.width * 2;
            canvas.height = svg.viewBox.baseVal.height * 2;
            canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
            link.href = canvas.toDataURL('image/png');
            link.removeAttribute('aria-disabled');
        } finally {
            URL.revokeObjectURL(svgUrl);
        }
    };
    image.onerror = () => {
        URL.revokeObjectURL(svgUrl);
        link.textContent = 'PNG unavailable';
    };
    image.src = svgUrl;
}
</script>
"""


@dataclass(frozen=True)
class MapLayout:
    positions: dict[str, tuple[float, float]]
    roles: dict[str, str]
    geographic: bool
    x_domain: tuple[float, float]
    y_domain: tuple[float, float]
    longitude_scale: float

    def point(self, lon, lat):
        return (
            WIDTH * (lon * self.longitude_scale - self.x_domain[0]) / (self.x_domain[1] - self.x_domain[0]),
            HEIGHT * (self.y_domain[1] - lat) / (self.y_domain[1] - self.y_domain[0]),
        )


def map_layout(network: Network) -> MapLayout:
    producers = {option.site for option in network.production}
    roles = {site: ("Customer" if kind == "Customer" else
                    "Production Facility" if site in producers else "Other Facility")
             for site, kind in network.sites.items()}
    positions = {}
    for row in read_table(network.source / "input" / "Sites.csv"):
        try:
            lat, lon = float(row["Site_lat"]), float(row["Site_long"])
        except (KeyError, TypeError, ValueError):
            continue
        if math.isfinite(lat) and math.isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180:
            positions[row["s(SITES)"]] = (lon, lat)
    if positions.keys() == roles.keys() and len(set(positions.values())) > 1:
        xs, ys = zip(*positions.values())
        center_y = (min(ys) + max(ys)) / 2
        # Scale longitude at the network's midpoint latitude, then use one scale for both axes.
        longitude_scale = math.cos(math.radians(center_y))
        center_x = (min(xs) + max(xs)) / 2 * longitude_scale
        half_y = max(0.5, (max(ys) - min(ys)) * 0.60,
                     (max(xs) - min(xs)) * longitude_scale * 0.56 * HEIGHT / WIDTH)
        half_x = half_y * WIDTH / HEIGHT
        return MapLayout(positions, roles, True,
                         (center_x - half_x, center_x + half_x),
                         (center_y - half_y, center_y + half_y), longitude_scale)
    positions = {}
    for x, role in enumerate(SITE_STYLES):
        sites = sorted(site for site in roles if roles[site] == role)
        for i, site in enumerate(sites):
            positions[site] = (x, 0.5 if len(sites) == 1 else 0.8 - 0.6 * i / (len(sites) - 1))
    return MapLayout(positions, roles, False, (-0.32, 2.35), (0.03, 1), 1)


@lru_cache(maxsize=1)
def outlines():
    return json.loads((ASSETS / "north-america-outlines.json").read_text(encoding="utf-8"))


def selected_flow_rows(report):
    return report["flows"] if report["status"] == "optimal" else []


def flow_totals(flows):
    totals = defaultdict(float)
    for flow in flows:
        totals[flow["origin"], flow["destination"]] += flow["units"]
    return totals


def changed_pairs(before, after):
    fields = ("origin", "destination", "product", "mode")
    old = {tuple(f[k] for k in fields): f["units"] for f in before}
    new = {tuple(f[k] for k in fields): f["units"] for f in after}
    return {key[:2] for key in old.keys() | new.keys() if abs(old.get(key, 0) - new.get(key, 0)) > 1e-6}


def _tooltip_group(label, content):
    safe_label = escape(label)
    return (f'<g class="plan-map-mark" tabindex="0" role="button" aria-pressed="false" '
            f'aria-label="{safe_label}"><title>{safe_label}</title>{content}</g>')


def _route_line(start, end, stroke, width):
    x, y = start
    dx, dy = end[0] - x, end[1] - y
    if not (dx or dy):
        return (f'<circle cx="{x:.2f}" cy="{y:.2f}" r="9" fill="transparent" '
                f'class="map-route-stroke" stroke="{stroke}" stroke-width="{width:.2f}"/>')
    angle = math.degrees(math.atan2(dy, dx))
    arrow_x, arrow_y = x + dx * 0.72, y + dy * 0.72
    path = f"M{x:.2f} {y:.2f}L{end[0]:.2f} {end[1]:.2f}"
    return (
        f'<path d="{path}" fill="none" stroke="transparent" stroke-width="8" '
        'vector-effect="non-scaling-stroke" pointer-events="stroke"/>'
        f'<path d="{path}" fill="none" stroke="{stroke}" class="map-route-stroke" '
        f'stroke-width="{width:.2f}" vector-effect="non-scaling-stroke"/>'
        f'<path d="M4 0L-3 -2.5L-3 2.5Z" fill="{stroke}" '
        f'transform="translate({arrow_x:.2f} {arrow_y:.2f}) rotate({angle:.2f})"/>'
    )


def _site_marker(role, x, y, affected):
    color = CLOSURE_COLOR if affected else SITE_STYLES[role][1]
    if role == "Production Facility":
        shape = '<path d="M0 -6L6 0L0 6L-6 0Z"/>'
    elif role == "Other Facility":
        shape = '<rect x="-4" y="-4" width="8" height="8"/>'
    else:
        shape = '<circle r="4"/>'
    return (f'<g transform="translate({x:.2f} {y:.2f})" fill="{color}" '
            f'stroke="#ffffff" stroke-width="1">{shape}</g>')


def plan_map(network, layout, report, flows, title, max_units, *, changed=frozenset(),
             closed=None, affected=frozenset(), changes_only=False):
    closed = closed or {}
    layers = ['<rect width="960" height="540" fill="#f2f6fa"/>']
    if layout.geographic:
        paths = []
        for ring in outlines():
            coords = "L".join(f"{x:.2f} {y:.2f}" for x, y in (layout.point(*pt) for pt in ring))
            paths.append(f'<path d="M{coords}Z"/>')
        layers.append('<g fill="#fbfcfe" stroke="#b6c4d2" stroke-width="1" '
                      'pointer-events="none">' + "".join(paths) + '</g>')

    detail = defaultdict(list)
    for flow in flows:
        detail[flow["origin"], flow["destination"]].append(
            f"Product {flow['product']} · Mode {flow['mode']}: {flow['units']:,.12g} units")
    totals = flow_totals(flows)
    routes = totals.keys() | closed.keys()
    for pair in sorted(routes, key=lambda pair: (pair in changed or pair in closed, pair)):
        if changes_only and pair not in changed and pair not in closed:
            continue
        origin, destination = pair
        start, end = layout.point(*layout.positions[origin]), layout.point(*layout.positions[destination])
        units = totals.get(pair, 0)
        width = 0.8 + 1.1 * math.sqrt(units / max(1, max_units))
        stroke = CHANGED_COLOR if pair in changed else SHIPMENT_COLOR
        contents = _route_line(start, end, stroke, width) if units else ""
        label = [f"{origin} → {destination} · {units:,.12g} shipment units", *detail[pair]]
        if pair in closed:
            x, y = ((a + b) / 2 for a, b in zip(start, end))
            contents += (f'<g transform="translate({x:.2f} {y:.2f})">'
                         '<circle r="6" fill="white"/>'
                         f'<path d="M-3.5 -3.5L3.5 3.5M-3.5 3.5L3.5 -3.5" '
                         f'stroke="{CLOSURE_COLOR}" stroke-width="1.8"/></g>')
            label.append("Closed options: " + ", ".join(closed[pair]))
        layers.append(_tooltip_group("\n".join(label), contents))

    production = defaultdict(list)
    for row in report["production"] if report["status"] == "optimal" else ():
        production[row["site"]].append(f"{row['product']}: {row['units']:,.12g}")
    demand = defaultdict(list)
    for (site, product), units in network.demand.items():
        demand[site].append(f"{product}: {units:,.12g}")
    collocated = defaultdict(list)
    for site, position in layout.positions.items():
        collocated[position].append(site)
    for position, sites in collocated.items():
        x, y = layout.point(*position)
        labels = []
        markers = []
        for site in sites:
            role = layout.roles[site]
            labels.append(f"{site} · {role}")
            if demand[site]:
                labels.append("Demand: " + " | ".join(demand[site]))
            if production[site]:
                labels.append("Planned production: " + " | ".join(production[site]))
            markers.append(_site_marker(role, x, y, site in affected))
        layers.append(_tooltip_group("\n".join(labels),
                                     '<circle r="8" fill="transparent" '
                                     f'cx="{x:.2f}" cy="{y:.2f}"/>' + "".join(markers)))
    layers.append('<rect x=".5" y=".5" width="959" height="539" fill="none" stroke="#8395a8" '
                  'vector-effect="non-scaling-stroke" pointer-events="none"/>')
    safe_title = escape(title)
    filename = "scenario-network.png" if title.startswith("Scenario") else "baseline-network.png"
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
           f'viewBox="0 0 {WIDTH} {HEIGHT}" preserveAspectRatio="xMidYMid meet" '
           f'role="group" aria-label="{safe_title} shipping map">'
           + "".join(layers) + '</svg>')
    # Streamlit sanitizes inline SVG. Pass the local, escaped diagram as data to the static script.
    encoded = b64encode(svg.encode()).decode("ascii")
    return (f'<figure><figcaption>{safe_title}</figcaption>'
            f'<div data-map-svg="{encoded}"></div>'
            '<div class="plan-map-details" role="status">Select a site or shipment line for details.</div>'
            f'<a class="plan-map-download" download="{filename}" data-pending="true" '
            f'aria-disabled="true" aria-label="Download {safe_title} map PNG">Download PNG</a></figure>')


def map_panel(*maps):
    return MAP_CSS + '<div class="plan-maps">' + "".join(maps) + '</div>' + MAP_SCRIPT
