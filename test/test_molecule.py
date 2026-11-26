from core.compare.molecule import DictMolecule

electron = 0.0005485

a = DictMolecule({"C": 19, "H": 24, "O": 1, "N":2})
b = DictMolecule({"C": 19, "H": 25, "O": 1, "N":2})
print(a.mass)
print(b.mass - electron)
