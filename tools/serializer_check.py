"""Check that ModelSerializer Meta.fields only name real model fields / declared fields / model attributes."""
import ast, os, sys
ROOT = sys.argv[1]

def parse(p): return ast.parse(open(p).read())

def model_attrs(app_dir):
    """class name -> set of attribute names (fields, methods, properties, nested)"""
    out = {}
    p = os.path.join(app_dir, "models.py")
    if not os.path.exists(p): return out
    for c in [n for n in parse(p).body if isinstance(n, ast.ClassDef)]:
        attrs = {"id", "pk", "created_at", "updated_at"}
        for b in c.body:
            if isinstance(b, ast.Assign):
                for t in b.targets:
                    if isinstance(t, ast.Name):
                        attrs.add(t.id)
                        attrs.add(t.id + "_id")
            elif isinstance(b, (ast.FunctionDef,)):
                attrs.add(b.name)
        if c.name == "User":
            attrs |= {"username", "first_name", "last_name", "email", "is_active", "date_joined", "last_login", "password", "is_staff", "is_superuser"}
        out[c.name] = attrs
    return out

def evaluate(node, env):
    if isinstance(node, (ast.List, ast.Tuple)):
        out = []
        for e in node.elts:
            if isinstance(e, ast.Starred):
                out += evaluate(e.value, env)
            else:
                out.append(evaluate(e, env))
        return out
    if isinstance(node, ast.Constant): return node.value
    if isinstance(node, ast.Name):
        if node.id in env: return env[node.id]
        raise KeyError(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return evaluate(node.left, env) + evaluate(node.right, env)
    raise KeyError(ast.dump(node)[:40])

bad, skipped, checked = [], 0, 0
for base, _, files in os.walk(os.path.join(ROOT, "apps")):
    if "serializers.py" not in files: continue
    app_dir = base
    models = {}
    # models of this app plus imported ones from other apps (search all)
    for b2, _, f2 in os.walk(os.path.join(ROOT, "apps")):
        if "models.py" in f2: models.update(model_attrs(b2))
    tree = parse(os.path.join(base, "serializers.py"))
    env = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
            try: env[n.targets[0].id] = evaluate(n.value, env)
            except KeyError: pass
    for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
        meta = next((b for b in cls.body if isinstance(b, ast.ClassDef) and b.name == "Meta"), None)
        if meta is None: continue
        model = fields = None
        for b in meta.body:
            if isinstance(b, ast.Assign) and isinstance(b.targets[0], ast.Name):
                if b.targets[0].id == "model" and isinstance(b.value, ast.Name): model = b.value.id
                if b.targets[0].id == "fields":
                    try: fields = evaluate(b.value, env)
                    except KeyError: fields = None
        if model is None or fields is None or model not in models:
            if model and fields is None: skipped += 1
            continue
        declared = set()
        for b in cls.body:
            if isinstance(b, ast.Assign) and isinstance(b.targets[0], ast.Name): declared.add(b.targets[0].id)
            if isinstance(b, ast.FunctionDef) and b.name.startswith("get_"): declared.add(b.name[4:])
        checked += 1
        for f in fields:
            if f not in declared and f not in models[model]:
                bad.append(f"{os.path.relpath(base, ROOT)}/serializers.py {cls.name}: field '{f}' not on {model} or declared")
print("\n".join(bad) or "all checked serializer fields exist")
print(f"{checked} serializers checked, {skipped} skipped (non-literal fields)")
