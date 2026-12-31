"""Depth-tested OpenGL rendering with a parallel instance-ID attachment."""
import moderngl as gl
import numpy as np

from .normals import computed_normals, crease_edges

VERTEX = """
#version 330
in vec3 position, vertex_colour, vertex_normal, sharp_edges;
noperspective out vec3 barycentric;
flat out vec3 sharp;
uniform bool use_vertex_colour, use_vertex_normal;
uniform vec3 material_colour;
out vec3 pigment;
uniform mat3 basis;
uniform float inverse_distance;
uniform vec3 centre, scale;
out vec3 eye, eye_normal;
void main() {
    barycentric = mat3(1.0)[gl_VertexID % 3];
    sharp = sharp_edges;
    pigment = use_vertex_colour ? vertex_colour : material_colour;
    eye = basis * (position - centre);
    eye_normal = use_vertex_normal ? basis * vertex_normal : vec3(0.0);
    float w = 1.0 - eye.z * inverse_distance;
    gl_Position = vec4(eye * scale, w);
    if (inverse_distance > 0.0) {
        gl_Position.z = 0.9999 * w - 0.002;
    }
}
"""

FRAGMENT = """
#version 330
in vec3 eye, eye_normal;
in vec3 pigment;
uniform vec3 identity;
uniform bool selected, lines, overlay;
uniform float wire_scale, brightness;
uniform int lamp_count;
uniform vec3 ambient, directions[4], light_colours[4];
noperspective in vec3 barycentric;
flat in vec3 sharp;
layout(location=0) out vec4 colour;
layout(location=1) out vec4 pick;
void main() {
    pick = vec4(identity, 1.);
    float opacity = 0.;
    if (wire_scale > 0.) {
        // Screen distance to each edge. Discard interiors to preserve wireframe picking.
        vec3 dx = dFdx(barycentric), dy = dFdy(barycentric);
        vec3 distance_px = barycentric / max(sqrt(dx*dx + dy*dy), vec3(1e-8));
        vec3 width = mix(vec3(.42), vec3(1.05), sharp) * wire_scale;
        vec3 coverage = clamp(width + .5 - distance_px, 0., 1.) * mix(vec3(.32), vec3(1.), sharp);
        opacity = max(coverage.x, max(coverage.y, coverage.z));
        if (!overlay) {
            if (opacity < .01) {
                discard;
            }
            colour = vec4(selected ? vec3(.22,.94,1.) : pigment * .67, opacity);
            return;
        }
    }
    vec3 n = normalize(cross(dFdx(eye), dFdy(eye)));
    if (dot(eye_normal, eye_normal) > 1e-12) {
        // Match the face-normal lighting convention on back-facing triangles.
        n = normalize(gl_FrontFacing ? eye_normal : -eye_normal);
    }
    float rim = pow(1.0 - abs(n.z), 3.0);
    vec3 rgb = ambient * (pigment * (.56 + .12*n.y) + .09*rim);
    for (int i = 0; i < lamp_count; ++i) {
        vec3 light = normalize(directions[i]);
        float diffuse = max(0.0, dot(n, light));
        vec3 halfway = light + vec3(0,0,1);
        float spec = length(halfway) > 1e-5 ? pow(max(0.,dot(n,normalize(halfway))),28.) : 0.;
        rgb += light_colours[i] * (pigment * .52 * diffuse + .18*spec);
    }
    rgb *= brightness;
    if (selected) {
        rgb = mix(rgb, vec3(.22, .94, 1.), .53) + .25*rim;
    }
    if (overlay) {
        // Use the shaded surface itself, including vertex colours and selection.
        // Lighten ink on dark material so the triangulation remains readable.
        vec3 surface = clamp(rgb, 0., 1.);
        float luminance = dot(surface, vec3(.2126, .7152, .0722));
        vec3 ink = luminance < .22 ? mix(surface, vec3(1.), .62) : surface * .14;
        rgb = mix(surface, ink, opacity * .90);
    }
    colour = vec4(lines ? (selected ? vec3(.22,.94,1.) : pigment) : rgb, 1.);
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
            self.computed_arrays = {}
            self.crease_arrays = {}
            for part in scene.parts:
                mesh = part.mesh
                if mesh not in self.arrays:
                    self.arrays[mesh] = self.mesh_array(
                        ctx, mesh.vertices, mesh.colours, mesh.normals, mesh.faces)
        self.scene = scene
        self.bounds = [(p.mesh.vertices.min(axis=0), p.mesh.vertices.max(axis=0))
                       for p in scene.parts]
        self.depth = max(float(abs(p.mesh.vertices).max()) for p in scene.parts)

    def mesh_array(self, ctx, vertices, colours, normals, faces=None, sharp=None):
        attributes = []
        for values, fmt, name in ((vertices.astype("f4"), "3f", "position"),
                                  (colours, "3f1", "vertex_colour"),
                                  (normals, "3f", "vertex_normal"),
                                  (sharp, "3f1", "sharp_edges")):
            if values is not None:
                buffer = ctx.buffer(values.tobytes())
                self.mesh_resources.append(buffer)
                attributes.append((buffer, fmt, name))
        indices = None
        if faces is not None:
            indices = ctx.buffer(faces.astype("u4").tobytes())
            self.mesh_resources.append(indices)
        array = ctx.vertex_array(self.program, attributes, indices)
        self.mesh_resources.append(array)
        return array

    def computed_array(self, ctx, mesh):
        if mesh not in self.computed_arrays:
            corners = mesh.faces.ravel()
            colours = mesh.colours[corners] if mesh.colours is not None else None
            self.computed_arrays[mesh] = self.mesh_array(
                ctx, mesh.vertices[corners], colours, computed_normals(mesh.vertices, mesh.faces))
        return self.computed_arrays[mesh]

    def crease_array(self, ctx, mesh, mode):
        key = mesh, mode
        if key not in self.crease_arrays:
            corners = mesh.faces.ravel()
            colours = mesh.colours[corners] if mesh.colours is not None else None
            computed = computed_normals(mesh.vertices, mesh.faces) if mode == "computed" else None
            normals = computed
            if mode == "provided" and mesh.normals is not None:
                normals = mesh.normals[corners]
            sharp = crease_edges(mesh, mode, computed=computed)
            flags = np.repeat(sharp, 3, axis=0).astype("u1") * 255
            self.crease_arrays[key] = self.mesh_array(
                ctx, mesh.vertices[corners], colours, normals, sharp=flags)
        return self.crease_arrays[key]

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
            options.lighting.apply(self.program)
            creases = options.wireframe in ("creases", "overlay")
            self.program["overlay"].value = options.wireframe == "overlay"
            ctx.wireframe = options.wireframe is True
            if options.cull:
                ctx.enable(gl.CULL_FACE)
            else:
                ctx.disable(gl.CULL_FACE)
            camera = state.camera
            inverse = 0.8 / camera.span if options.perspective else 0.
            self.program["inverse_distance"].value = inverse
            self.program["lines"].value = ctx.wireframe
            self.program["wire_scale"].value = self.samples if creases else 0.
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
                self.program["use_vertex_normal"].value = (
                    options.normals == "computed" or
                    (options.normals == "provided" and part.mesh.normals is not None))
                self.program["identity"].value = tuple(c/255 for c in index.to_bytes(3, "little"))
                self.program["selected"].value = part.path in state.selected
                if creases:
                    array = self.crease_array(ctx, part.mesh, options.normals)
                elif options.normals == "computed":
                    array = self.computed_array(ctx, part.mesh)
                else:
                    array = self.arrays[part.mesh]
                array.render()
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
