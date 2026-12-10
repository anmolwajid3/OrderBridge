# Working on the code with patch files

Claude has no direct access to the GitHub repository, so changes travel as
patch files.

## First time

```bash
unzip orderbridge.zip && cd orderbridge
git init && git add . && git commit -m "Initial OrderBridge"
git remote add origin <your GitHub repo URL>
git push -u origin main
```

## Applying a patch from Claude

```bash
git checkout -b fix/<short-name>        # optional but recommended
git apply --check change.patch          # dry run: tells you if it fits
git apply change.patch
pytest -q                               # tests should pass
git add -A && git commit -m "<what changed>"
```

If `git apply --check` fails, your copy differs from what Claude expected.
Zip your current project (without `data/`, `private_data/`, `.venv/`) and
upload it so Claude can make the patch against your exact version:

```bash
git archive --format=zip -o orderbridge-current.zip HEAD
```

## Reporting a problem

Send Claude:

1. what you did (e.g. "uploaded PO….PDF"),
2. what you expected and what happened,
3. the terminal output (error text) or a screenshot,
4. for wrong values: the order number and the field. Do not paste real
   customer data into public places such as GitHub issues.
