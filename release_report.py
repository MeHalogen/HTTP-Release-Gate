"""Render local, self-contained CI evidence. No response content or endpoint names."""
from html import escape


def percent(sample):
    pct = sample["success_pct"]
    return "Skipped" if pct is None else f"{pct:g}%"


def explain(report):
    baseline = report.get("baseline")
    if baseline and baseline["decision"] != "pass":
        return "Baseline failed its own check. Check the reference service before comparing builds."
    if report["ready"] != "ok":
        return f"Readiness failed ({report['ready']}). No work requests were sent to the candidate."
    if report["decision"] == "pass":
        return "The candidate met all configured limits."
    if report.get("reason") == "drop":
        return (f"Success fell by {report['drop_pp']:g} percentage points. "
                f"The allowed drop is {report['max_drop_pp']} points.")
    return f"Success was {percent(report)}, below the required {report['minimum_pct']}%."


def card(name, sample):
    failed = {item["request"]: item["outcome"] for item in sample["failures"]}
    cells = []
    for index in range(1, sample["samples"] + 1):
        label = escape(failed.get(index, "ok"))
        style = ' class="bad"' if index in failed else ""
        cells.append(f'<li{style} title="Request {index} · {label}">{index}</li>')
    details = " · ".join(f"#{index} {escape(reason)}" for index, reason in failed.items())
    good = sample["outcomes"].get("ok", 0)
    count = f"{good}/{sample['samples']} successful" if cells else "Sampling skipped"
    return (f'<section><h2>{name} <strong>{percent(sample)}</strong></h2>'
            f'<p>Readiness <b>{escape(sample["ready"])}</b> &nbsp; / &nbsp; {count}</p>'
            f'<ol>{"".join(cells)}</ol><div class="errors">{details}</div></section>')


def html_report(report):
    decision = report["decision"].upper()
    label = "Synthetic demo" if "demo" in report else "Local HTTP check"
    color = "#ffad92" if decision == "BLOCK" else "#70ecc2"
    cards = card("Baseline", report["baseline"]) if "baseline" in report else ""
    cards += card("Candidate", report)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Release Check · {decision}</title>
<style>
*{{box-sizing:border-box}}body{{background:#0c1621;color:#f0f5fa;margin:0;font:16px/1.55 system-ui,sans-serif}}
main{{max-width:860px;margin:4vw auto;padding:20px}}header,footer{{color:#a4b9ce;font:14px/1.6 monospace}}
header{{letter-spacing:1px;text-transform:uppercase}}h1{{margin:24px 0 0;color:{color};font-size:42px}}
p{{margin:4px 0 16px;color:#c9d8e8}}section{{margin:20px 0;border:1px solid #32485c;
padding:20px;border-radius:14px;background:#142333;break-inside:avoid}}
h2{{display:flex;justify-content:space-between;margin:0;font-size:22px}}strong{{font-variant-numeric:tabular-nums}}
ol{{display:grid;grid-template-columns:repeat(10,1fr);gap:6px;list-style:none;padding:0;margin:0}}
li{{background:#174a46;color:#99f3de;font:600 14px/2.6 monospace;text-align:center;border-radius:5px}}
.bad{{background:#75332e;color:#ffe1d7;text-decoration:underline}}.errors{{color:#ffb49d;font:15px/1.6 monospace}}
.errors:not(:empty){{margin-top:12px}}@media(max-width:550px){{ol{{grid-template-columns:repeat(5,1fr)}}}}
</style><main><header>Release Check &nbsp; / &nbsp; {label}</header>
<h1>{decision}</h1><p>{escape(explain(report))}</p>{cards}
<footer>Minimum success {report['minimum_pct']}% · Each tile is one sequential request.
Underlined requests failed. No deployment changes were made.</footer></main></html>
"""
