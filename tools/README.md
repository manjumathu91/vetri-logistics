# Static checks (no Django needed)

These small scripts were used to check the code in an environment where Django could not be installed.
They do not replace the test suite; they catch typos early. Run from the project root:

```
python tools/static_check.py .       # undefined names, broken imports between project modules
python tools/route_check.py .        # URL names used in tests exist
python tools/serializer_check.py .   # ModelSerializer fields exist on their models
python tools/lookup_check.py .       # ORM lookup paths (a__b__c) resolve against the models
```

Known harmless output: `route_check` may list fragments of f-strings (for example `trips-summary-`), and
`lookup_check` lists `date__gte`/`date__lte` filter expressions (valid on DateTime fields).
