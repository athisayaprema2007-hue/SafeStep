def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))
r = "src/buddy/responders.py"
s = open(r, encoding="utf-8", newline="").read().replace("\r\n", "\n")
a = s.index("        items, unnamed = [], 0\n")
b = s.index('''        parts.append("The camera shows what looks like " + said''')
new = '''        # v9.17: things without a name are counted per direction, not listed one by one ("3 things I can't name
        # ahead"); a single one is worded as before ("something I can't name ahead").
        WH = {"ahead": "ahead", "left": "to the left", "right": "to the right"}
        items, unnamed = [], {}
        for o in sorted(objs, key=lambda o: (not o.get("in_path"), order.get(o.get("pos"), 3))):
            name = o.get("name")
            where = WH.get(o.get("pos"), "")
            if not name:
                unnamed[where] = unnamed.get(where, 0) + 1
                continue
            item = f"{('an ' if name[:1].lower() in 'aeiou' else 'a ') + name} {where}".strip()
            if item not in items:
                items.append(item)
        head, more = items[:3], len(items) - 3
        if more > 0:
            head.append(f"{more} more")
        for where, k in unnamed.items():
            head.append((("something" if k == 1 else f"{k} things") + f" I can't name {where}").strip())
        said = head[0] if len(head) == 1 else ", ".join(head[:-1]) + (", and " if len(head) > 2 else " and ") + head[-1]
'''
open(r, "w", encoding="utf-8", newline="\n").write(s[:a] + new + s[b:])
print("patched")
