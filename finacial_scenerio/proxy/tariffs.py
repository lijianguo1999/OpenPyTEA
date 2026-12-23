"""Reference industrial tariffs used by the annual catalog."""
SUBREGIONS = {"CN-SN", "CN-GD", "CN-NM"}
BANDS = {
    "CN-LN": "110(66)千伏",
    "CN-GD": "35-110千伏",
    "CN-SD": "110-220千伏以下",
    "CN-TJ": "110千伏-220千伏(不含)",
}


def choose_power(region, quotes):
    if region.startswith("CN-"):
        selected = [
            q for q in quotes if q.details["variant"].endswith("/两部制/" + BANDS.get(region, "110千伏"))
        ]
        if region == "CN-ZJ":
            selected = [q for q in selected if "/大工业用电/" in q.details["variant"]]
        if len(selected) > 1:
            raise ValueError(f"Ambiguous industrial price in {region}")
        return selected[0] if selected else None
    for band in ("IG", "IF", "IE"):
        selected = [q for q in quotes if q.details["variant"] == band]
        if len(selected) > 1:
            raise ValueError(f"Ambiguous industrial price in {region}")
        if selected:
            return selected[0]
    return None


