# rca-labels

Labelling schema, validator and inter-annotator agreement tools for the CI/CD failure RCA dataset
(M.Tech dissertation, phase W3–4: Data collection and labelling).

```
configs/   label_schema.json, categories.yaml, masking_patterns.yaml
src/       rca_labels: validator, agreement metrics, CLI
tests/     pytest suite
docs/      labelling_guide.md  (start here)
examples/  synthetic_labels.jsonl  (invented data only)
```

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest && mypy src
rca-validate examples/synthetic_labels.jsonl
rca-agreement labels_A01.jsonl labels_A02.jsonl
```

Never commit real company logs, hostnames or credentials. Mask first, then label.
