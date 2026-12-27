"""TASK-005 R3: applies an ordered list of literal replacement rules to a file.

The rules file is NOT distributed. Its "from" literals are exactly the private
content removed from the distribution (personal paths, local user name, names
of other projects, private report file names, local session paths). Only the
rule ids, their categories and the neutral markers ("to") are documented, in
docs/TASK-005-R3-SANITIZATION.md.

Usage:
  python3 -I scripts/lib/sanitize_apply.py <rules.json> <src> <dst>

Writes <dst> and prints one line "<rule-id>=<replacements>" per rule that
matched. Deterministic: rules are applied in file order, each one to the
output of the previous one, on the UTF-8 text, with no other change (line
endings and the final newline are kept).
"""
import json
import sys


def main():
    rules_path, src, dst = sys.argv[1:4]
    with open(rules_path, encoding="utf-8") as f:
        rules = json.load(f)
    assert rules.get("version") == 1, "versão de regras não suportada"
    with open(src, encoding="utf-8", newline="") as f:
        text = f.read()
    counts = []
    for r in rules["rules"]:
        n = text.count(r["from"])
        if n:
            text = text.replace(r["from"], r["to"])
            counts.append(f'{r["id"]}={n}')
    with open(dst, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    print(" ".join(counts))


if __name__ == "__main__":
    main()
