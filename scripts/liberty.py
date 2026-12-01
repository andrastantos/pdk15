"""A small Liberty reader: groups, simple attributes (name : value ;) and complex attributes (name(args) ;).
parse(text) returns the top group; a group is {'type', 'args', 'attrs': {name: value}, 'complex': [(name, args)],
'groups': [group]}."""
import re

_tok = re.compile(r'\s*(?:(/\*.*?\*/)|("(?:[^"\\]|\\.)*")|([{}();:,])|([^\s{}();:,"]+))', re.S)

def _tokens(text):
    text = text.replace("\\\n", " ")
    pos = 0
    while True:
        m = _tok.match(text, pos)
        if not m or m.end() == pos:
            break
        pos = m.end()
        if m.group(1):
            continue
        yield m.group(2) or m.group(3) or m.group(4)

def parse(text):
    toks = list(_tokens(text))
    i = 0
    def unq(s):
        return s[1:-1] if s.startswith('"') else s
    def group(gtype, args):
        nonlocal i
        g = {"type": gtype, "args": args, "attrs": {}, "complex": [], "groups": []}
        while i < len(toks) and toks[i] != "}":
            name = toks[i]; i += 1
            if toks[i] == ":":
                i += 1
                val = []
                while toks[i] != ";":
                    val.append(unq(toks[i])); i += 1
                i += 1
                g["attrs"][name] = " ".join(val)
            elif toks[i] == "(":
                i += 1
                a = []
                while toks[i] != ")":
                    if toks[i] != ",":
                        a.append(unq(toks[i]))
                    i += 1
                i += 1
                if i < len(toks) and toks[i] == "{":
                    i += 1
                    g["groups"].append(group(name, a))
                    i += 1  # }
                else:
                    if i < len(toks) and toks[i] == ";":
                        i += 1
                    g["complex"].append((name, a))
            else:
                raise SyntaxError("unexpected %r after %r" % (toks[i], name))
        return g
    assert toks[0] == "library"
    i = 2
    name = unq(toks[i]); i += 2
    assert toks[i] == "{"; i += 1
    return group("library", [name])

def sub(g, gtype):
    return [x for x in g["groups"] if x["type"] == gtype]
