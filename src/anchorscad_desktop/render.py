"""Depth-tested OpenGL rendering with a parallel instance-ID attachment."""
import moderngl as gl
import numpy as np

VERTEX = """
#version 330
in vec3 position, vertex_colour;
uniform bool use_vertex_colour;
uniform vec3 material_colour;
out vec3 pigment;
uniform mat3 basis;
uniform float inverse_distance;
uniform vec3 centre, scale;
out vec3 eye;
void main() {
    pigment = use_vertex_colour ? vertex_colour : material_colour;
    eye = basis * (position - centre);
    float w = 1.0 - eye.z * inverse_distance;
    gl_Position = vec4(eye * scale, w);
    if (inverse_distance > 0.0) gl_Position.z = 0.9999 * w - 0.002;
}
"""

FRAGMENT = """
#version 330
in vec3 eye;
in vec3 pigment;
uniform vec3 identity;
uniform bool selected, lines;
layout(location=0) out vec4 colour;
layout(location=1) out vec4 pick;
void main() {
    vec3 n = normalize(cross(dFdx(eye), dFdy(eye)));
    vec3 light = normalize(vec3(-0.45, 0.84, 0.58));
    float diffuse = max(0.0, dot(n, light));
    float rim = pow(1.0 - abs(n.z), 3.0);
    float spec = pow(max(0.,dot(n, normalize(light + vec3(0,0,1)))), 28.);
    vec3 rgb = pigment * (.56 + .52 * diffuse + .12*n.y) + .18*spec + .09*rim;
    if (selected) rgb = mix(rgb, vec3(.22, .94, 1.), .53) + .25*rim;
    colour = vec4(lines ? (selected ? vec3(.22,.94,1.) : pigment) : rgb, 1.);
    pick = vec4(identity, 1.);
}
"""


GUIDE_FRAGMENT = """
#version 330
uniform vec4 ink;
out vec4 colour;
void main() {
    colour = ink;
}
"""


class Renderer:
    def __init__(self, scene):
        self.context = gl.create_standalone_context(require=330)
        self.frame = None
        self.resources = []
        with self.context as ctx:
            self.program = ctx.program(vertex_shader=VERTEX, fragment_shader=FRAGMENT)
            self.guide = ctx.program(vertex_shader=VERTEX, fragment_shader=GUIDE_FRAGMENT)
            self.strokes = ctx.buffer(reserve=4096, dynamic=True)
            self.lines = ctx.vertex_array(self.guide, [(self.strokes, "3f", "position")])
            self.resources.extend((self.lines, self.strokes, self.guide))
        self.mesh_resources = []
        self.set_scene(scene)

    def set_scene(self, scene):
        with self.context as ctx:
            for resource in self.mesh_resources:
                resource.release()
            self.mesh_resources.clear()
            self.arrays = {}
            for part in scene.parts:
                mesh = part.mesh
                if mesh not in self.arrays:
                    points = ctx.buffer(mesh.vertices.astype("f4").tobytes())
                    indices = ctx.buffer(mesh.faces.astype("u4").tobytes())
                    attributes = [(points, "3f", "position")]
                    if mesh.colours is not None:
                        colours = ctx.buffer(mesh.colours.tobytes())
                        self.mesh_resources.append(colours)
                        attributes.append((colours, "3f1", "vertex_colour"))
                    array = ctx.vertex_array(self.program, attributes, indices)
                    self.arrays[mesh] = array
                    self.mesh_resources.extend((array, indices, points))
        self.scene = scene
        self.bounds = [(p.mesh.vertices.min(axis=0), p.mesh.vertices.max(axis=0))
                       for p in scene.parts]
        self.depth = max(float(abs(p.mesh.vertices).max()) for p in scene.parts)

    def release_frame(self):
        if self.frame:
            self.guide_frame.release()
            for buffer in (*self.frame.color_attachments, self.frame.depth_attachment):
                buffer.release()
            self.frame.release()
            self.frame = None

    def render(self, state, width, height):
        if state.scene is not self.scene:
            self.set_scene(state.scene)
        with self.context as ctx:
            # Supersample small windows while bounding readback cost on larger displays.
            self.samples = 2 if width * height <= 950_000 else 1
            size = (width * self.samples, height * self.samples)
            if not self.frame or self.frame.size != size:
                self.release_frame()
                self.frame = ctx.framebuffer([ctx.renderbuffer(size), ctx.renderbuffer(size)],
                                             ctx.depth_renderbuffer(size))
                # Share depth with the mesh but never write into the picking attachment.
                self.guide_frame = ctx.framebuffer([self.frame.color_attachments[0]],
                                                   self.frame.depth_attachment)
            self.frame.use()
            self.frame.clear(0, 0, 0, 0)
            ctx.enable(gl.DEPTH_TEST)
            options = state.display
            ctx.wireframe = options.wireframe
            if options.cull:
                ctx.enable(gl.CULL_FACE)
            else:
                ctx.disable(gl.CULL_FACE)
            camera = state.camera
            inverse = 0.8 / camera.span if options.perspective else 0.
            self.program["inverse_distance"].value = inverse
            self.program["lines"].value = options.wireframe
            factor = 2 * min(width, height) / camera.span
            depth = 2 * (self.depth + max(map(abs, camera.target))) + 1
            self.program["basis"].write(camera.basis().T.astype("f4").tobytes())
            self.program["centre"].value = camera.target
            self.program["scale"].value = (factor / width, factor / height, -1 / depth)
            for index, part in enumerate(self.scene.parts, 1):
                if part.path in state.visibility.hidden:
                    continue
                rgb = bytes.fromhex(part.material.colour[1:])
                self.program["material_colour"].value = tuple(c/255 for c in rgb)
                self.program["use_vertex_colour"].value = part.mesh.colours is not None
                self.program["identity"].value = tuple(c/255 for c in index.to_bytes(3, "little"))
                self.program["selected"].value = part.path in state.selected
                self.arrays[part.mesh].render()
            if options.axes or options.box:
                self.draw_guides(state, width, height)
            return self.frame.read(components=4), size

    def draw_guides(self, state, width, height):
        from .guides import axis_lines, box_geometry

        ctx = self.context
        self.guide_frame.use()
        ctx.disable(gl.CULL_FACE)
        ctx.wireframe = False
        for key in ("basis", "centre", "scale", "inverse_distance"):
            self.guide[key].write(self.program[key].read())

        def draw(vertices, colour, mode=gl.LINES):
            data = np.asarray(vertices, dtype="f4").tobytes()
            if len(data) > self.strokes.size:
                self.strokes.orphan(len(data))
            self.strokes.write(data)
            self.guide["ink"].value = colour
            self.lines.render(mode, vertices=len(vertices))

        if state.display.axes:
            lo = np.min([b[0] for b in self.bounds], axis=0)
            hi = np.max([b[1] for b in self.bounds], axis=0)
            half = float(np.linalg.norm(hi-lo))/2
            ctx.line_width = self.samples
            for rgb, lines in axis_lines(state.camera, state.display, half, width, height):
                draw(lines, (*rgb, 1.))
        visible = [b for p, b in zip(self.scene.parts, self.bounds)
                   if p.path not in state.visibility.hidden]
        if state.display.box and visible:
            edges, faces = box_geometry(visible)
            ctx.line_width = self.samples
            draw(edges, (.18, .64, .94, 1.))
            if state.display.box == 2:
                ctx.enable(gl.BLEND)
                ctx.blend_func = gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA
                draw(faces, (.18, .64, .94, .24), gl.TRIANGLES)
                ctx.disable(gl.BLEND)
        ctx.line_width = 1
        self.frame.use()

    def pick(self, x, y):
        if not self.frame:
            return ()
        x, y = x * self.samples, y * self.samples
        if not (0 <= x < self.frame.width and 0 <= y < self.frame.height):
            return ()
        with self.context:
            pixel = self.frame.read((x, self.frame.height-1-y, 1, 1), attachment=1, components=3)
        index = int.from_bytes(pixel, "little")
        return (self.scene.parts[index-1].path,) if index else ()

    def close(self):
        with self.context:
            self.release_frame()
            for resource in (*self.mesh_resources, *self.resources):
                resource.release()
            self.program.release()
        self.context.release()
