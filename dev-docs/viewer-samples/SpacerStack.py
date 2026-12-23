"""Run with Python to write SpacerStack.3mf in the current directory."""
from pathlib import Path

import anchorscad as ad


@ad.shape
@ad.datatree(frozen=True)
class Spacer(ad.CompositeShape):
    height: float = 18
    outer_radius: float = 12
    bore_radius: float = 6

    def build(self):
        body = ad.Cylinder(h=self.height, r=self.outer_radius, fn=60)
        bore = ad.Cylinder(h=self.height + 1, r=self.bore_radius, fn=60)
        maker = body.solid("outer").at("centre")
        maker.add(bore.hole("bore").at("centre"))
        return maker


@ad.shape
@ad.datatree(frozen=True)
class SpacerStack(ad.CompositeShape):
    height: float = 18
    bore_radius: float = 6

    def build(self):
        def ring(name, material, colour, height, radius):
            spacer = Spacer(height=height, outer_radius=radius, bore_radius=self.bore_radius)
            # Portable 3MF uses the material label for each region in the Parts tree.
            return (
                spacer.solid(name)
                .part(ad.Part(name))
                .material(ad.Material(f"{name} - {material}"))
                .colour(colour)
                .at("outer", "base")
            )

        stack = ring("Foot", "PETG", (0.12, 0.42, 0.82), 4, 18)
        sleeve = ring("Sleeve", "PLA", (1, 0.52, 0.08), self.height, 12)
        seal = ring("Seal", "TPU", (0.12, 0.75, 0.54), 3, 14)
        # Face the base of each new ring towards the top of the previous one.
        stack.add_at(sleeve, "Foot", "outer", "top", post=ad.ROTX_180)
        stack.add_at(seal, "Sleeve", "outer", "top", post=ad.ROTX_180)
        return stack.solid("stack").at("Foot", "outer", "base", post=ad.ROTX_180)


if __name__ == "__main__":
    from pythonopenscad.threemf import write_3mf

    output = Path("SpacerStack.3mf")
    model = ad.render(SpacerStack()).rendered_shape
    write_3mf(model.setMetadataName("Spacer stack"), str(output))
    print(output.resolve())
