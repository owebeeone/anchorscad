"""Geometry-based corner normals for the desktop viewer."""
import numpy as np

from .scene import unit_normals

NORMAL_EPSILON = 1e-9  # Absolute per-component tolerance for wireframe continuity.
SHARP_ANGLE = 52.5  # Match Manifold's default, in degrees.


def computed_normals(vertices, faces):
    """Smooth across shared edges up to the sharp angle, preserving wider creases."""
    points = vertices[faces]
    edges = np.roll(points, -1, axis=1) - points
    cross = np.cross(edges[:, 0], -edges[:, 2])
    directions = unit_normals(cross)

    first, second, successors = _shared_edges(vertices, faces)
    cosine = np.einsum("ij,ij->i", directions[first // 3], directions[second // 3])
    smooth = cosine >= np.cos(np.deg2rad(SHARP_ANGLE))
    first, second = first[smooth], second[smooth]
    left = np.concatenate((first, successors[first]))
    right = np.concatenate((successors[second], second))

    # A corner's smoothing group is the connected fan reached through smooth
    # edges. Corners touching only at a point stay in separate groups.
    groups = np.arange(faces.size)
    while True:
        a, b = groups[left], groups[right]
        separate = a != b
        if not separate.any():
            break
        np.minimum.at(groups, np.maximum(a[separate], b[separate]),
                      np.minimum(a[separate], b[separate]))
        groups = groups[groups]

    corner_dots = np.einsum("ijk,ijk->ij", edges, -np.roll(edges, 1, axis=1))
    angles = np.arctan2(np.linalg.norm(cross, axis=1)[:, None], corner_dots)
    weighted = (directions[:, None, :] * angles[:, :, None]).reshape(-1, 3)
    sums = np.zeros_like(weighted)
    np.add.at(sums, groups, weighted)
    return unit_normals(sums[groups]).astype(np.float32)


def _shared_edges(vertices, faces):
    # Join the corners of shared edges even when the mesh has split attributes
    # or has no vertex sharing at all (as with STL). Leave the source indices alone.
    _, position_ids = np.unique(vertices, axis=0, return_inverse=True)
    starts = position_ids[faces].ravel()
    successors = np.roll(np.arange(faces.size).reshape(faces.shape), -1, axis=1).ravel()
    ends = starts[successors]
    low, high = np.minimum(starts, ends), np.maximum(starts, ends)
    order = np.lexsort((high, low))
    adjacent = (low[order[:-1]] == low[order[1:]]) & (high[order[:-1]] == high[order[1:]])
    # Boundary edges and edges with more than two incident faces stay sharp.
    pairs = adjacent & ~np.r_[False, adjacent[:-1]] & ~np.r_[adjacent[1:], False]
    first, second = order[:-1][pairs], order[1:][pairs]
    opposite_winding = (starts[first] == ends[second]) & (starts[first] != ends[first])
    return first[opposite_winding], second[opposite_winding], successors


def crease_edges(mesh, mode, *, computed=None):
    """Mark the edge opposite each corner, including open and nonmanifold edges."""
    vertices, faces = mesh.vertices, mesh.faces
    if mode == "computed":
        normals = computed if computed is not None else computed_normals(vertices, faces)
    else:
        triangles = vertices[faces]
        directions = unit_normals(np.cross(triangles[:, 1] - triangles[:, 0],
                                          triangles[:, 2] - triangles[:, 0]))
        normals = np.repeat(directions, 3, axis=0)
        if mode == "provided" and mesh.normals is not None:
            supplied = unit_normals(mesh.normals)[faces.ravel()]
            valid = np.any(supplied, axis=1)
            normals[valid] = supplied[valid]

    first, second, successors = _shared_edges(vertices, faces)

    def matches(a, b):
        delta = np.abs(normals[a] - normals[b])
        return (delta <= NORMAL_EPSILON).all(axis=1) & normals[a].any(axis=1)

    smooth = matches(first, successors[second]) & matches(successors[first], second)
    sharp = np.ones(faces.size, dtype=bool)
    sharp[first[smooth]] = sharp[second[smooth]] = False
    return np.roll(sharp.reshape(faces.shape), -1, axis=1)
