import ast, glob, json, collections
hit, miss = collections.defaultdict(set), collections.defaultdict(set)
for path in glob.glob("cov/**/*.json", recursive=True):
    files = json.load(open(path))["files"]
    print("INPUT", path, len(files))
    for name, data in files.items():
        name = name.replace("\\", "/")
        if "document_search/" not in name:
            continue
        name = "document_search/" + name.split("document_search/", 1)[1]
        hit[name].update(data["executed_lines"])
        miss[name].update(data["missing_lines"])
limits = json.load(open("tests/complexity_baseline.json"))
total = collections.Counter()
rows = []
def walk(node, prefix, name, lines):
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            own = f"{prefix}.{child.name}" if prefix else child.name
            key = f"{name}:{own}"
            if key in limits:
                inside = {n for n in lines if child.lineno < n <= child.end_lineno}
                got = inside & hit[name]
                gaps = sorted(inside - got)
                rows.append((round(100 * len(got) / max(1, len(inside))), len(gaps), limits[key]["max"], key))
            walk(child, own, name, lines)
        else:
            walk(child, prefix, name, lines)
for name in sorted(hit):
    lines = hit[name] | miss[name]
    area = "test tool" if "/test_run" in name else "ui" if "/ui/" in name else "logic"
    total[area, "all"] += len(lines); total[area, "hit"] += len(hit[name])
    try:
        walk(ast.parse(open(name, encoding="utf-8").read()), "", name, lines)
    except FileNotFoundError:
        print("GONE", name)
for area in ("logic", "ui", "test tool"):
    print("AREA", area, total[area, "hit"], total[area, "all"], round(100 * total[area, "hit"] / max(1, total[area, "all"]), 1))
print("FOUND", len(rows), "of", len(limits))
for percent, gaps, limit, key in sorted(rows):
    if percent < 80:
        print("LOW", percent, gaps, limit, key)
