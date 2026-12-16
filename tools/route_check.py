import ast, os, re, sys
ROOT = sys.argv[1]
names = set()
# explicit path(name=...)
for base, _, files in os.walk(os.path.join(ROOT, "apps")):
    for f in files:
        p = os.path.join(base, f)
        if f == "urls.py":
            tree = ast.parse(open(p).read())
            viewsets = {}
            for n in ast.walk(tree):
                if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "path":
                    for kw in n.keywords:
                        if kw.arg == "name": names.add(kw.value.value)
                if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "register":
                    vs = n.args[1].id
                    bn = [kw.value.value for kw in n.keywords if kw.arg == "basename"][0]
                    viewsets[vs] = bn
            # actions
            vp = os.path.join(base, "views.py")
            if viewsets and os.path.exists(vp):
                vt = ast.parse(open(vp).read())
                for cls in [c for c in vt.body if isinstance(c, ast.ClassDef) and c.name in viewsets]:
                    bn = viewsets[cls.name]
                    methods = {m.name for m in cls.body if isinstance(m, ast.FunctionDef)}
                    # std routes depending on defined methods / mixins (approximate: accept list+detail always)
                    names.update({f"{bn}-list", f"{bn}-detail"})
                    for m in cls.body:
                        if isinstance(m, ast.FunctionDef):
                            for d in m.decorator_list:
                                if isinstance(d, ast.Call) and getattr(d.func, "id", "") == "action":
                                    url_name = next((kw.value.value for kw in d.keywords if kw.arg == "url_name"), m.name.replace("_", "-"))
                                    names.add(f"{bn}-{url_name}")
bad = []
pat = re.compile(r"^(trip|trips|mechanical|sos|document|driver|vehicle|mechanic|notification|device|delivery|user|auth|report|health|schema|swagger)[a-z-]*$")
for base, _, files in os.walk(os.path.join(ROOT, "apps")):
    for f in files:
        if not f.endswith(".py") or "tests" not in base:
            continue
        p = os.path.join(base, f)
        for n in ast.walk(ast.parse(open(p).read())):
            vals = []
            if isinstance(n, ast.Constant) and isinstance(n.value, str): vals = [n.value]
            if isinstance(n, ast.JoinedStr):
                continue
            for v in vals:
                if pat.match(v) and "-" in v and v not in names:
                    bad.append(f"{os.path.relpath(p, ROOT)}:{n.lineno}: unknown route name '{v}'")
print("\n".join(sorted(set(bad))) or "all route names used in tests exist")
print(len(names), "route names known")
