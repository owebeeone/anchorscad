'''
An isosceles triangle quilt pattern.


'''

import anchorscad as ad
import anchorscad_models.quilting.patterns.pat_utils as pu
import numpy as np

_SIZE_SCALE = 1.0

@ad.datatree
class Triangle:

    base_w: float = 150 * _SIZE_SCALE
    th: float = 213.6 * _SIZE_SCALE
    side_margin: float = 0.25 * 25.4 * _SIZE_SCALE # 1/4 inch margin

    def triangle(self, c: ad.PathBuilderPrimitives):
        c.move((0, 0))
        c.line((-self.base_w / 2, 0), 'base-lhs')
        c.line((0, self.th), 'lhs')
        c.line((self.base_w / 2, 0), 'rhs')
        c.line((0, 0), 'base-rhs')
        
    def margin(self, c: ad.PathBuilderPrimitives):
        side_l = np.sqrt(self.th**2 + (self.base_w / 2)**2)
        sinr = self.th / side_l
        cosr = (self.base_w / 2) / side_l
        x_margin = self.side_margin / sinr
        y_margin = self.side_margin / cosr
        c.move((0, 0))
        c.line((-self.base_w / 2 - x_margin, 0), 'm-base-lhs')
        c.line((0, self.th + y_margin), 'm-lhs')
        c.line((self.base_w / 2 + x_margin, 0), 'm-rhs')
        c.line((0, 0), 'm-base-rhs')
        

    def build(self) -> ad.Path:
        builder = ad.PathBuilder(multi=True)

        # with builder.construction() as c:
        #     self.triangle(c)
        
        self.triangle(builder)
        #self.margin(builder)

        return builder.build()

@ad.shape
@ad.datatree
class TriangleShape(ad.CompositeShape):
    '''A six-petal quilt pattern: inner circle plus six outward arcs.'''
    triangle: ad.Node[Triangle] = ad.dtfield(ad.ShapeNode(Triangle,), doc='The triangle pattern')
    path: ad.Path = ad.dtfield(self_default=lambda s: s.triangle().build())
    h: float = ad.dtfield(1.5, 'The height of the shape')
    linear_extrude: ad.Node = ad.ShapeNode(ad.LinearExtrude)
    fn: int = ad.dtfield(64, 'The number of facets for the extrusion')

    def build(self) -> ad.Maker:
        maker = self.linear_extrude().solid('extrusion').at()
        return maker
    

@ad.shape
@ad.datatree
class TriangleShape2(TriangleShape):
    '''A six-petal quilt pattern: inner circle plus six outward arcs.'''
    th: float = ad.dtfield(np.sqrt((270)**2 - (200/2)**2), 'The height of the shape')
    base_w: float = ad.dtfield(200, 'The base width of the shape')
    
MAIN_DEFAULT=ad.ModuleDefault(all=True)
if __name__ == '__main__':
    pu.main(TriangleShape().path, base_name='triangle', argv=['--csq', '--pdf', '--pdf-stroke=0.05'])
    pu.main(TriangleShape2().path, base_name='triangle_2', argv=['--csq', '--pdf', '--pdf-stroke=0.05'])
    ad.anchorscad_main(False)

