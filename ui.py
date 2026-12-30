"""Presentation helpers. Only trusted markup, escaped snapshot values and Maps URLs."""

from datetime import date
from base64 import b64encode
from html import escape
import re
import streamlit as st


def artwork(markup):
    # Streamlit sanitizes inline SVG. Package only the static illustration as an image.
    before, svg = markup.split("<svg ", 1)
    body, after = svg.split("</svg>", 1)
    source = '<svg xmlns="http://www.w3.org/2000/svg" ' + body + "</svg>"
    data = b64encode(source.encode()).decode("ascii")
    st.html(f'{before}<img alt="" src="data:image/svg+xml;base64,{data}">{after}')


def brand():
    artwork(
        """<div class="pb-brand"><svg width="39" height="39" viewBox="0 0 40 40" aria-hidden="true">
    <circle cx="20" cy="20" r="19" fill="#65e2c8"/>
    <path d="M30 9 22 23 9 30l8-14Z" fill="#10202a"/><path d="m30 9-8 14-5-7Z" fill="#087869"/>
    <circle cx="20" cy="20" r="2.6" fill="#fff"/>
    </svg>PlanBro <span>AI</span></div>"""
    )


def hero():
    # Layered alpine postcard, drawn locally so the landing page needs no network.
    trees = "".join(
        f'<use href="#pb-pine" transform="translate({x} {y}) scale({size})"/>'
        for x, y, size in [
            (415, 247, 0.45),
            (433, 243, 0.65),
            (450, 244, 0.41),
            (471, 241, 0.8),
            (491, 241, 0.6),
            (699, 217, 0.58),
            (711, 209, 0.76),
            (726, 205, 0.65),
            (738, 211, 1.1),
            (760, 212, 0.54),
            (775, 217, 1.6),
            (802, 224, 1.2),
        ]
    )
    artwork(
        """<section class="pb-hero">
    <svg viewBox="0 0 820 280" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
    <defs>
    <linearGradient id="pb-sky" x2="0" y2="1"><stop stop-color="#315776"/><stop offset=".47" stop-color="#f39176"/><stop offset=".77" stop-color="#ffd79c"/></linearGradient>
    <linearGradient id="pb-water" x2="0" y2="1"><stop stop-color="#fcbd93"/><stop offset=".35" stop-color="#589da6"/><stop offset="1" stop-color="#104858"/></linearGradient>
    <linearGradient id="pb-shade"><stop stop-color="#102732"/><stop offset=".41" stop-color="#102732"/><stop offset=".68" stop-color="#102732" stop-opacity="0"/></linearGradient>
    <path id="pb-pine" d="M0 0v-15h-20l10-17h-6l10-18h-5L0-79l11 29H6l10 18h-6l10 17H2V0Z"/>
    </defs>
    <path fill="url(#pb-sky)" d="M0 0h820v280H0z"/>
    <circle cx="661" cy="102" r="46" fill="#ffe3ab"/>
    <path d="M485 75h95m-68 6h100m103 11h86m-120 7h65" stroke="#ffd1ac" stroke-width="2" opacity=".6"/>
    <path d="m580 44 6 3 7-6m10 13 5 2 5-4m-50 5 5 2 4-4" fill="none" stroke="#193448" stroke-width="2"/>
    <path fill="#9d6571" d="m380 159 110-83 36 29 24-14 70 48 32-15 21 10 80-54 67 43v81H380z"/>
    <path fill="#48546b" d="m415 162 120-99 33 32 12-5 81 76 45-36 44-17 70-62v148H415z"/>
    <path fill="#ffd3b1" d="m484 105 51-42 33 32 12-5 23 23-27-14-10 8-32-32 6 23-13-10-12 17 6-19zm286-10 50-44v22l-15-3-9 17-6-6z"/>
    <path fill="#204656" d="m240 85 243 40 64 25 39 4 65 32 74-40 39-6 56-46v114H240z"/>
    <path fill="url(#pb-water)" d="M0 181h820v99H0z"/>
    <path d="M613 187h77m-53 6h40m-48 7h71m-62 8h34m-12 10h35m-105-9h18m91-19h42" stroke="#ffdaad" opacity=".8" stroke-width="2"/>
    <path fill="#113544" d="M820 135q-43 26-92 28l-64 21 156 4ZM230 95l280 65 113 28-393 8Z"/>
    <path fill="#0c2834" d="M820 181Q689 215 604 242l-82 38h298ZM240 160l250 57 64 27 49 36H240Z"/>
    <g fill="#0b2630">"""
        + trees
        + """</g>
    <path fill="#0a202b" d="m820 218-148 10-122 40-65 12h335z"/>
    <path d="M755 221Q560 246 653 254T696 280h-96q87-16 22-20t-4-18z" fill="#68838a"/>
    <path d="M755 221Q559 250 637 256T648 280" fill="none" stroke="#ffcf94" stroke-dasharray="9 9"/>
    <path fill="url(#pb-shade)" d="M0 0h820v280H0z"/>
    </svg>
    <div class="pb-copy"><div class="pb-kicker">WEEKEND PLANNER</div>
    <h1>Where to next?</h1><p>Tell me where you’re starting and what you’d like to spend. I’ll plan the stops and compare rewards.</p></div></section>"""
    )


def timeline(stops):
    parts = []
    last = None
    for stop in stops:
        if stop["date"] != last:
            last = stop["date"]
            parts.append(
                '<div class="pb-day">'
                + date.fromisoformat(last).strftime("%A, %b %d")
                + "</div>"
            )
        name = escape(stop["place"])
        url = stop["map_url"]
        if url.startswith("https://www.google.com/maps/search/?"):
            name = f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer">{name} ↗</a>'
        parts.append(f"""<div class="pb-stop"><time>{escape(stop['time'])}</time>
        <div><div class="pb-label">{escape(stop['label'])}</div>{name}
        <div class="pb-note">{escape(stop.get('tip',''))}</div></div></div>""")
    return '<div class="pb-timeline">' + "".join(parts) + "</div>"


def spending(plan):
    rows = []
    for line in plan["breakdown"]:
        match = re.fullmatch(r"(.+?) (\$[\d,.]+) · (.+) \(\+(\$[\d,.]+)\)", line)
        if not match:
            rows.append(f"<div>{escape(line)}</div>")
            continue
        label, cost, card, earned = map(escape, match.groups())
        rows.append(
            f'<div class="pb-expense"><div>{label}<small>{card}</small></div><div>{cost}<small>+{earned}</small></div></div>'
        )
    return '<div class="pb-costs">' + "".join(rows) + "</div>"
