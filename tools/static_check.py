"""Poor man's lint (no Django needed): undefined names, bad intra-project imports, unused imports (info)."""
import ast, builtins, os, sys

ROOT = sys.argv[1]
PY = []
for base, _, files in os.walk(ROOT):
    if any(p in base for p in ("__pycache__", ".venv", "migrations")):
        continue
    PY += [os.path.join(base, f) for f in files if f.endswith(".py")]

def module_path(dotted):
    parts = dotted.split(".")
    for cand in (os.path.join(ROOT, *parts) + ".py", os.path.join(ROOT, *parts, "__init__.py")):
        if os.path.exists(cand):
            return cand
    return None

def top_level_names(path):
    tree = ast.parse(open(path).read())
    names = set()
    for node in ast.walk(tree) if False else tree.body:
        for n in ast.walk(node) if isinstance(node, (ast.If, ast.Try, ast.With)) else [node]:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(n.name)
            elif isinstance(n, ast.Assign):
                for t in n.targets:
                    for x in ast.walk(t):
                        if isinstance(x, ast.Name):
                            names.add(x.id)
            elif isinstance(n, (ast.AnnAssign, ast.AugAssign)) and isinstance(n.target, ast.Name):
                names.add(n.target.id)
            elif isinstance(n, ast.Import):
                for a in n.names:
                    names.add((a.asname or a.name).split(".")[0])
            elif isinstance(n, ast.ImportFrom):
                for a in n.names:
                    names.add(a.asname or a.name)
    return names

problems = []
BUILTINS = set(dir(builtins)) | {"__file__", "__name__", "__doc__"}
for path in sorted(PY):
    src = open(path).read()
    tree = ast.parse(src)
    rel = os.path.relpath(path, ROOT)
    # ---- imports of project modules
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0 and node.module.split(".")[0] in ("apps", "config"):
            target = module_path(node.module)
            if target is None:
                problems.append(f"{rel}:{node.lineno}: module not found: {node.module}")
                continue
            names = top_level_names(target)
            for a in node.names:
                sub = module_path(node.module + "." + a.name)
                if a.name != "*" and a.name not in names and sub is None:
                    problems.append(f"{rel}:{node.lineno}: '{a.name}' not defined in {node.module}")
        if isinstance(node, ast.ImportFrom) and node.level > 0:
            pkg = os.path.dirname(path)
            for _ in range(node.level - 1):
                pkg = os.path.dirname(pkg)
            base = os.path.join(pkg, *(node.module.split(".") if node.module else []))
            target = base + ".py" if os.path.exists(base + ".py") else (os.path.join(base, "__init__.py") if os.path.exists(os.path.join(base, "__init__.py")) else None)
            if target is None:
                problems.append(f"{rel}:{node.lineno}: relative module not found: {'.'*node.level}{node.module or ''}")
                continue
            names = top_level_names(target)
            for a in node.names:
                sub = os.path.exists(os.path.join(base, a.name + ".py"))
                if a.name != "*" and a.name not in names and not sub:
                    problems.append(f"{rel}:{node.lineno}: '{a.name}' not defined in relative {node.module or '.'}")
    # ---- undefined names (over-approximate scope)
    defined = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(n.name)
            if not isinstance(n, ast.ClassDef):
                for a in n.args.args + n.args.kwonlyargs + n.args.posonlyargs:
                    defined.add(a.arg)
                if n.args.vararg: defined.add(n.args.vararg.arg)
                if n.args.kwarg: defined.add(n.args.kwarg.arg)
        elif isinstance(n, ast.Lambda):
            for a in n.args.args + n.args.kwonlyargs:
                defined.add(a.arg)
            if n.args.vararg: defined.add(n.args.vararg.arg)
            if n.args.kwarg: defined.add(n.args.kwarg.arg)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            defined.add(n.id)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            defined.add(n.name)
        elif isinstance(n, ast.Import):
            for a in n.names: defined.add((a.asname or a.name).split(".")[0])
        elif isinstance(n, ast.ImportFrom):
            for a in n.names: defined.add(a.asname or a.name)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            defined.update(n.names)
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in defined and n.id not in BUILTINS:
            problems.append(f"{rel}:{n.lineno}: undefined name '{n.id}'")
    # ---- unused imports (info only, skip __init__ / re-exports / tests helpers)
    if not rel.endswith("__init__.py"):
        imported = {}
        for n in tree.body:
            if isinstance(n, ast.Import):
                for a in n.names: imported[(a.asname or a.name).split(".")[0]] = n.lineno
            elif isinstance(n, ast.ImportFrom) and n.module != "__future__":
                for a in n.names: imported[a.asname or a.name] = n.lineno
        used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.value.id for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
        for name, line in imported.items():
            if name not in used and name not in src.split("__all__")[-1:][0][:0]:
                problems.append(f"{rel}:{line}: (info) unused import '{name}'")

hard = [p for p in problems if "(info)" not in p]
info = [p for p in problems if "(info)" in p]
print("\n".join(hard) or "no hard problems")
print(f"--- {len(info)} informational unused imports")
print("\n".join(info))
