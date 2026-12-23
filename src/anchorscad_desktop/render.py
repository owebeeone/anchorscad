"""Depth-tested OpenGL rendering with a parallel instance-ID attachment."""
import moderngl as gl
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

VERTEX = """
#version 330
in vec3 position;
uniform mat3 basis;
uniform vec3 centre, scale;
out vec3 eye;
void main() {
    eye = basis * (position - centre);
    gl_Position = vec4(eye * scale, 1.0);
}
"""

FRAGMENT = """
#version 330
in vec3 eye;
uniform vec3 pigment, identity;
uniform bool selected;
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
    colour = vec4(rgb, 1.);
    pick = vec4(identity, 1.);
}
"""


class Renderer:
    def __init__(self, scene):
        self.context = gl.create_standalone_context(require=330)
        self.scene = scene
        self.frame = None
        self.resources = []
        with self.context as ctx:
            self.program = ctx.program(vertex_shader=VERTEX, fragment_shader=FRAGMENT)
            self.arrays = {}
            for part in scene.parts:
                mesh = part.mesh
                if mesh not in self.arrays:
                    points = ctx.buffer(mesh.vertices.astype("f4").tobytes())
                    indices = ctx.buffer(mesh.faces.astype("u4").tobytes())
                    array = ctx.vertex_array(self.program, [(points, "3f", "position")], indices)
                    self.arrays[mesh] = array
                    self.resources.extend((array, indices, points))
        self.depth = max(float(abs(p.mesh.vertices).max()) for p in scene.parts)

    def release_frame(self):
        if self.frame:
            for buffer in (*self.frame.color_attachments, self.frame.depth_attachment):
                buffer.release()
            self.frame.release()
            self.frame = None

    def render(self, state, width, height):
        with self.context as ctx:
            # Supersample small windows while bounding readback cost on larger displays.
            self.samples = 2 if width * height <= 950_000 else 1
            size = (width * self.samples, height * self.samples)
            if not self.frame or self.frame.size != size:
                self.release_frame()
                self.frame = ctx.framebuffer([ctx.renderbuffer(size), ctx.renderbuffer(size)],
                                             ctx.depth_renderbuffer(size))
            self.frame.use()
            self.frame.clear(0, 0, 0, 0)
            ctx.enable(gl.DEPTH_TEST)
            camera = state.camera
            factor = 2 * min(width, height) / camera.span
            depth = 2 * (self.depth + max(map(abs, camera.target))) + 1
            self.program["basis"].write(camera.basis().T.astype("f4").tobytes())
            self.program["centre"].value = camera.target
            self.program["scale"].value = (factor / width, factor / height, -1 / depth)
            for index, part in enumerate(self.scene.parts, 1):
                if part.path in state.visibility.hidden:
                    continue
                rgb = bytes.fromhex(part.material.colour[1:])
                self.program["pigment"].value = tuple(c/255 for c in rgb)
                self.program["identity"].value = tuple(c/255 for c in index.to_bytes(3, "little"))
                self.program["selected"].value = part.path in state.selected
                self.arrays[part.mesh].render()
            pixels = self.frame.read(components=4)
            image = QImage(pixels, *size, QImage.Format_RGBA8888).mirrored()
            if self.samples > 1:
                return image.scaled(width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            return image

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
            for resource in self.resources:
                resource.release()
            self.program.release()
        self.context.release()
