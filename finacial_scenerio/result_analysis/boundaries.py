"""One-time cartographic simplification. GeoJSON output is cached for offline builds."""
from pathlib import Path
import json
import sys
from shapely.geometry import shape, box, mapping
import shapefile


def save(name, features):
    obj = {"type": "FeatureCollection", "features": features}
    path = Path(__file__).resolve().parents[2] / "frontend-paper/src/batch/maps" / (name + ".json")
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))


def feature(id, g):
    return dict(
        type="Feature",
        properties={"name": id},
        geometry=mapping(g.simplify(0.042, preserve_topology=True)),
    )


if __name__ == "__main__":
    src = Path(sys.argv[1])
    reg = json.loads(
        (
            Path(__file__).resolve().parents[2] / "outputs/scenario-uq-batch/D01/2024/manifest.json"
        ).read_text()
    )["regions"]
    names = {j["name"]: j["id"] for j in reg}
    cn = []
    for f in json.loads((src / "china.json").read_text())["features"]:
        name = f["properties"]["name"]
        id = next(
            (v for k, v in names.items() if v.startswith("CN") and name.startswith(k)), name or "南海"
        )
        cn.append(feature(id, shape(f["geometry"])))
    save("CN", cn)
    eu = []
    for rec in shapefile.Reader(str(src / "countries.zip")).iterShapeRecords():
        code = rec.record["ADM0_A3"]
        id = "EU-" + ("XKX" if code == "KOS" else code)
        if id in names.values():
            g = shape(rec.shape.__geo_interface__).buffer(0).intersection(box(-26, 34, 67, 72))
            eu.append(feature(id, g))
    save("EU", eu)
    assert set(names.values()) <= {f["properties"]["name"] for f in eu + cn}
