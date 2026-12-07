def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))
import re
p = "src/buddy/responders.py"
s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
i = s.index("WEATHER_FOLLOWUP = r\""); j = s.index("\n", i)
new = ('# 25 Nov 22:15 timing run: "i want to cook dinner tonight" was taken as a weather follow-up because of "tonight".\n'
       '# A follow-up is only a short phrase about the time or place: "what about tomorrow", "and in mumbai", "tonight".\n'
       'WEATHER_FOLLOWUP = (r"^(and |so |ok(ay)? )?((what|how) about )?(in [a-z ]+|tomorrow|today|tonight|later|"\n'
       '                    r"this (evening|afternoon|week)|the day after)( then| too)?$|^(and )?(what|how) about (the )?"\n'
       '                    r"(weather|rain|temperature)")')
open(p, "w", encoding="utf-8", newline="\n").write(s[:i] + new + s[j:])
print("patched")
