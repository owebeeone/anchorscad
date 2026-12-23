"""AnchorSCAD shapes with the built-in shape examples."""
import anchorscad as ad


@ad.shape
class Enclosure(ad.Box):
    pass


@ad.shape
@ad.datatree(frozen=True)
class Spacer(ad.CompositeShape):
    def build(self):
        ring = ad.Cylinder(h=18, r=12, fn=60).solid("outer").at("centre")
        ring.add(ad.Cylinder(h=19, r=6, fn=60).hole("bore").at("centre"))
        return ring
