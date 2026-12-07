import sys, ast
p = sys.argv[1]; s = open(p, encoding="utf-8", newline="").read()
def rep(a, b):
    global s
    assert s.count(a) == 1, a[:50]; s = s.replace(a, b)
rep('''REF = os.path.expanduser("~/safestep/dev_v916")       # v9.16.1, the build this one was made from (only read)''',
    '''REF = os.path.expanduser("~/safestep/v916_final/dev_v916")      # v9.16 exactly as delivered (never run from here)''')
rep('''        check(f"F3 flags off, supervisor {' '.join(opts) or '(no options)'}: commands identical to v9.16.1",
              mine == dry(REF, *opts), (mine, dry(REF, *opts)))''',
    '''        if "--speak-distance" in opts:               # that option did not exist in the delivered v9.16
            continue
        check(f"F3 flags off, supervisor {' '.join(opts) or '(no options)'}: commands identical to v9.16 as "
              f"delivered", mine == dry(REF, *opts), (mine, dry(REF, *opts)))''')
rep('''        check("F3 reference build dev_v916 is available for the comparison", False, REF)''',
    '''        check("F3 reference build v916_final is available for the comparison", False, REF)''')
ast.parse(s); open(p, "w", encoding="utf-8", newline="").write(s); print("ok")
