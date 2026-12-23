"""Two PythonOpenSCAD designs. The coupling keeps its two material regions."""
from math import cos, pi, sin

import pythonopenscad as p
from pythonopenscad.materials import Material


def disc(r, h, z=0):
    return p.Translate([0, 0, z])(p.Cylinder(h=h, r=r, _fn=96))


def Flange():
    holes = [p.Translate([23*cos(i*pi/4), 23*sin(i*pi/4), 0])(disc(2.5, 10, -1))
             for i in range(8)]
    base = p.Difference()(disc(30, 7), disc(9, 10, -1), *holes)
    return p.Color([0.21, 0.48, 0.78])(base).setDescriptor(Material("Flange"))


def Coupling():
    boss = p.Difference()(disc(16, 13, 7), disc(9, 16, 6))
    collar = p.Color([1, 0.58, 0.14])(boss).setDescriptor(Material("Collar"))
    return p.LazyUnion()(Flange(), collar)


PYTHONOPENSCAD_MODELS = [Flange, Coupling]
