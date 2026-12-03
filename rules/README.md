# rules/

YAML rule files used by the pipeline (dependency graph, consistency checks, regulatory references).

Every rule must carry:

```yaml
- id: net_qty.pdp_dual_units        # stable id, cited in brief rows and findings
  description: Net quantity on the principal display panel in metric and US customary units
  cfr_ref: "21 CFR 101.7"         # the section the rule is based on; never invented
  verified: false                   # stays false until a human checks the official text
  note: ""                          # what is uncertain about this rule
```

- `verified: false` is the default. Only a human flips it, after reading the official text.
- If no specific section is known, write `cfr_ref: null` and explain in `note`. Do not guess a section.
- No product-specific values here: rules describe categories (e.g. "animal-derived ingredient"), not one product.
