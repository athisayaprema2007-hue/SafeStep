import sys, ast
p = sys.argv[1]; s = open(p, encoding="utf-8", newline="").read()
a = '''    if not awake:
        if woke and conf >= min_conf:
'''
b = '''    if not awake:
        # asleep, only the full two-word phrase wakes ("everybody is here" was heard as "buddy" by the wake grammar)
        if woke and WAKE_RX.search(text).group(2) and conf >= min_conf:
'''
assert s.count(a) == 1; s = s.replace(a, b); ast.parse(s)
open(p, "w", encoding="utf-8", newline="").write(s)
p = sys.argv[2]; s = open(p, encoding="utf-8", newline="").read()
a = '''(False, "bye", 0.9, (False, "ignore")), (True, "what is ahead", 0.9, (True, "ask")),'''
b = '''(False, "bye", 0.9, (False, "ignore")), (False, "buddy", 0.9, (False, "ignore")),
         (False, "body is here", 0.9, (False, "ignore")), (True, "what is ahead", 0.9, (True, "ask")),'''
assert s.count(a) == 1; s = s.replace(a, b); ast.parse(s)
open(p, "w", encoding="utf-8", newline="").write(s)
print("fixed")
