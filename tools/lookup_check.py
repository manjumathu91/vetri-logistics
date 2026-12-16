import ast, os, re, sys
ROOT = sys.argv[1]
models = {}   # name -> {"fields": set, "rel": {name: target}}
for base, _, files in os.walk(os.path.join(ROOT, "apps")):
    if "models.py" not in files: continue
    tree = ast.parse(open(os.path.join(base, "models.py")).read())
    for c in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
        m = models.setdefault(c.name, {"fields": {"id", "pk", "created_at", "updated_at"}, "rel": {}})
        for b in c.body:
            if isinstance(b, ast.Assign) and isinstance(b.targets[0], ast.Name) and isinstance(b.value, ast.Call):
                fn = getattr(b.value.func, "attr", getattr(b.value.func, "id", ""))
                name = b.targets[0].id
                if fn in ("ForeignKey", "OneToOneField"):
                    a0 = b.value.args[0]
                    target = a0.value.split(".")[-1] if isinstance(a0, ast.Constant) else getattr(a0, "id", getattr(a0, "attr", ""))
                    if target in ("AUTH_USER_MODEL",) or (isinstance(a0, ast.Attribute) and a0.attr == "AUTH_USER_MODEL"): target = "User"
                    if target == "self": target = c.name
                    m["rel"][name] = target
                    m["fields"].add(name + "_id")
                elif fn.endswith("Field") or fn in ("BooleanField",):
                    m["fields"].add(name)
            elif isinstance(b, ast.Assign) and isinstance(b.targets[0], ast.Name):
                m["fields"].add(b.targets[0].id)
User = models.setdefault("User", {"fields": set(), "rel": {}})
User["fields"] |= {"id", "pk", "username", "email", "first_name", "last_name", "phone", "role", "is_active", "date_joined", "last_login", "password"}
# reverse relations
for name, m in list(models.items()):
    for fname, target in list(m["rel"].items()):
        if target in models:
            models[target]["rel"][name.lower()] = name
# related_name reverse
for base, _, files in os.walk(os.path.join(ROOT, "apps")):
    if "models.py" not in files: continue
    tree = ast.parse(open(os.path.join(base, "models.py")).read())
    for c in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
        for b in c.body:
            if isinstance(b, ast.Assign) and isinstance(b.value, ast.Call):
                rn = next((kw.value.value for kw in b.value.keywords if kw.arg == "related_name" and isinstance(kw.value, ast.Constant)), None)
                fn = getattr(b.value.func, "attr", "")
                if rn and rn != "+" and fn in ("ForeignKey", "OneToOneField"):
                    a0 = b.value.args[0]
                    target = a0.value.split(".")[-1] if isinstance(a0, ast.Constant) else getattr(a0, "id", getattr(a0, "attr", ""))
                    if isinstance(a0, ast.Attribute) and a0.attr == "AUTH_USER_MODEL": target = "User"
                    if target == "self": target = c.name
                    if target in models: models[target]["rel"][rn] = c.name
LOOKUPS = {"exact","iexact","contains","icontains","in","gt","gte","lt","lte","startswith","istartswith","isnull","date","year","month","day","range","regex"}
def resolves(path):
    segs = path.split("__")
    for start in models:
        cur, ok = start, True
        for i, s in enumerate(segs):
            m = models[cur]
            if s in m["rel"]:
                cur = m["rel"][s];
                if cur not in models: ok = False; break
            elif s in m["fields"]:
                ok = all(x in LOOKUPS for x in segs[i+1:])
                break
            elif s in LOOKUPS and i > 0:
                ok = all(x in LOOKUPS for x in segs[i:]); break
            else:
                ok = False; break
        else:
            ok = True
        if ok: return True
    return False
pat = re.compile(r"^[a-z][a-z_0-9]*(__[a-z][a-z_0-9]*)+$")
bad = set()
for base, _, files in os.walk(ROOT):
    if "migrations" in base: continue
    for f in files:
        if not f.endswith(".py"): continue
        p = os.path.join(base, f)
        tree = ast.parse(open(p).read())
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and pat.match(n.value) and not n.value.startswith("__"):
                if not resolves(n.value): bad.add(f"{os.path.relpath(p, ROOT)}:{n.lineno}: {n.value}")
            if isinstance(n, ast.Call):
                for kw in n.keywords:
                    if kw.arg and "__" in kw.arg and not kw.arg.startswith("__") and kw.arg not in ("pk__in",) and not resolves(kw.arg):
                        bad.add(f"{os.path.relpath(p, ROOT)}:{n.lineno}: kwarg {kw.arg}")
print("\n".join(sorted(bad)) or "all ORM lookup paths resolve")
