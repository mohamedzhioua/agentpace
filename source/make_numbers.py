"""python make_numbers.py <repo>: every number in the film comes from docs/example-forecast.json"""
import json, pathlib, sys
d = json.loads((pathlib.Path(sys.argv[1]) / "docs/example-forecast.json").read_text(encoding="utf-8")); f, s, film = d["forecast"], d["score"], d["film"]
p50, p80, p90 = (part.split(" ", 1)[1] for part in film["total"].split(": ")[1].split(", "))
N = dict(film, job="The job: building this release of agentpace itself.", command="agentpace estimate plan.json --record",
  human="Human part (review, testing, decisions, waiting between agent turns): not measured.", p50=p50, p80=p80, p90=p90,
  p50_s=f["p50_s"], p80_s=f["p80_s"], p90_s=f["p90_s"], actual_s=s["actual_s"], within80=s["within_p80"],
  stamp="INSIDE THE P80" if s["within_p80"] else "OUTSIDE THE P80", score="agentpace score <id> --session <ref>",
  sessions=int(film["sessions"]), inside=int(film["inside"]), outside=int(film["outside"]))
pathlib.Path(__file__).with_name("numbers.js").write_text("// Written by make_numbers.py from docs/example-forecast.json\nwindow.N = " + json.dumps(N, indent=1, ensure_ascii=False, sort_keys=True) + ";\n", encoding="utf-8", newline="\n")
